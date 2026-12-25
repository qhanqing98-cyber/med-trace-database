"""主数据服务：把"编码唯一、部分更新、启停、药品包装"这些规则集中到一处。

分层上的意义：路由只负责接参和组装响应，仓储只负责取数据；
**"能不能这么做"的判断全在这一层**。以后加"停用前必须没有未完结单据"
这类规则，只需要改这里，不会散落到 6 个路由里。

为什么没有删除接口？
主数据被历史单据引用（采购单指向供应商、入库批次指向药品）。删了之后
"这条采购单的供应商是谁"就永远答不出来，追溯链断掉。
所以停用（status=0）才是主数据的正确"删除"方式：新单据不能再选它，
历史单据仍然能完整回溯。
"""

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.exceptions import BizError
from app.core.response import BizCode
from app.models.masterdata import Customer, Drug, DrugPack, Location, Supplier, Warehouse
from app.repositories.base import DEFAULT_PAGE_SIZE, BaseRepository
from app.repositories.masterdata import (
    CustomerRepository,
    DrugRepository,
    LocationRepository,
    SupplierRepository,
    WarehouseRepository,
)
from app.schemas.masterdata import (
    DrugCreate,
    DrugPackIn,
    DrugUpdate,
    LocationCreate,
    LocationUpdate,
)


class BaseMasterDataService:
    """主数据服务的公共骨架。

    六类主数据的增改查逻辑高度相似，差别只在"哪张表、叫什么名字、
    编码怎么唯一"。把这三点声明出来，其余逻辑复用。
    """

    label: str = "主数据"  # 用于拼提示语："供应商不存在：id=9"
    repository: type[BaseRepository] = BaseRepository

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = self.repository(db)

    # ------------------------------------------------------------------
    # 读
    # ------------------------------------------------------------------
    def list_page(
        self,
        *,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        keyword: str | None = None,
        status: int | None = None,
        extra_filters: Sequence[Any] = (),
    ):
        """分页列表。返回 (本页数据, 总数, 页码, 每页条数)，由路由组装响应。

        参数刻意用**基本类型**而不是 PageQuery：
        PageQuery 里装的是 FastAPI 的 Query 声明对象，只在请求上下文里有意义；
        服务层不该依赖 Web 框架的对象，否则脚本、定时任务、单元测试
        想调用服务时都得伪造一个"假请求"。路由负责把 query 拆成三个值传进来。
        """
        stmt = self.repo.list_stmt(keyword=keyword, status=status, extra_filters=extra_filters)
        return self.repo.paginate(stmt, page, page_size)

    def get(self, obj_id: int):
        """按 id 取一条，不存在抛 2001。"""
        return self.repo.get_or_404(obj_id, self.label)

    # ------------------------------------------------------------------
    # 写
    # ------------------------------------------------------------------
    def create(self, payload: BaseModel):
        """新增。

        顺序很关键：**先查重再插入**，而且两步必须在同一个事务里。
        如果查重和插入分开成两个事务，中间的空隙正好够另一个请求插进同编码，
        查重就形同虚设（真正的兜底仍然是数据库唯一键）。
        """
        data = payload.model_dump()
        with transaction(self.db):
            self._ensure_code_unique(data["code"])
            obj = self.repo.model(**data)
            self.db.add(obj)

        # 事务结束后 refresh：把数据库生成的 created_at 读回来。
        # 不 refresh 的话，出参里 created_at 是 None（值在库里，但对象上还没有）。
        self.db.refresh(obj)
        return obj

    def update(self, obj_id: int, payload: BaseModel):
        """部分更新：只改用户传了的字段。

        `exclude_unset=True` 是这里的关键——它让"没传"与"传了 null"
        区分开。Update 模型里只有允许修改的字段（没有 code），
        所以 setattr 循环不存在"把编码也改了"的越权风险。
        """
        data = payload.model_dump(exclude_unset=True)
        with transaction(self.db):
            obj = self.repo.get_or_404(obj_id, self.label)
            for field, value in data.items():
                setattr(obj, field, value)

        self.db.refresh(obj)
        return obj

    def set_status(self, obj_id: int, status: int):
        """启用/停用。

        单独一个方法而不复用 update：状态变更往往要挂额外校验
        （例如"停用前不能有未完结单据"），语义上和改电话、改地址不是一类事。
        """
        with transaction(self.db):
            obj = self.repo.get_or_404(obj_id, self.label)
            obj.status = status

        self.db.refresh(obj)
        return obj

    # ------------------------------------------------------------------
    # 内部校验
    # ------------------------------------------------------------------
    def _ensure_code_unique(self, code: str) -> None:
        """编码查重。命中即抛 4001，话术里带上具体编码。

        这只是友好提示，并发下仍可能两个请求都通过查重，
        真正的防重由数据库唯一键完成（冲突时抛 1062 → 全局处理器转 4001）。
        """
        if self.repo.get_by_code(code) is not None:  # type: ignore[attr-defined]
            raise BizError(BizCode.CONSTRAINT_CONFLICT, f"{self.label}编码已存在：{code}")


class SupplierService(BaseMasterDataService):
    label = "供应商"
    repository = SupplierRepository


class CustomerService(BaseMasterDataService):
    label = "客户"
    repository = CustomerRepository


class WarehouseService(BaseMasterDataService):
    label = "仓库"
    repository = WarehouseRepository


class DrugService(BaseMasterDataService):
    """药品比其他主数据多一套包装换算，需要单独处理。"""

    label = "药品"
    repository = DrugRepository

    def create(self, payload: DrugCreate) -> Drug:
        """新增药品：药品与包装在同一个事务里落库。

        packs 从入参里摘出来单独处理，其余字段直接喂给模型。
        关系赋值 `drug.packs = [...]` 后，SQLAlchemy 会在 flush 时
        先插 drug、拿到自增 id，再用它插 drug_pack——外键自动填好。
        """
        data = payload.model_dump(exclude={"packs"})
        with transaction(self.db):
            self._ensure_code_unique(data["code"])
            drug = Drug(**data)
            drug.packs = [DrugPack(**pack.model_dump()) for pack in payload.packs]
            self.db.add(drug)

        return self.repo.get_detail(drug.id)

    def update(self, drug_id: int, payload: DrugUpdate) -> Drug:
        data = payload.model_dump(exclude_unset=True, exclude={"packs"})
        with transaction(self.db):
            drug = self.repo.get_or_404(drug_id, self.label)
            for field, value in data.items():
                setattr(drug, field, value)

            # 只有"显式传了 packs"才替换；没传就完全不动包装
            if "packs" in payload.model_fields_set:
                self._replace_packs(drug, payload.packs)

        return self.repo.get_detail(drug.id)

    def _replace_packs(self, drug: Drug, packs: Sequence[DrugPackIn] | None) -> None:
        """校验并整体替换包装。

        Update 模型里没有 base_unit（不允许改），但仍要校验新包装列表
        包含当前基本单位、且系数为 1——否则替换后库存换算立刻失效。
        """
        if not packs:
            raise BizError(BizCode.PARAM_ERROR, "包装列表不能为空，至少要保留基本单位")

        matched = [pack for pack in packs if pack.pack_unit == drug.base_unit]
        if not matched or matched[0].factor != 1:
            raise BizError(
                BizCode.PARAM_ERROR,
                f"包装列表必须包含基本单位「{drug.base_unit}」且换算系数为 1",
            )

        self.repo.replace_packs(drug.id, [DrugPack(**pack.model_dump()) for pack in packs])


class LocationService(BaseMasterDataService):
    """库位：编码只在同一仓库内唯一，所以增改都要带仓库维度校验。"""

    label = "库位"
    repository = LocationRepository

    def list_page(
        self,
        *,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        keyword: str | None = None,
        status: int | None = None,
        warehouse_id: int | None = None,
        extra_filters: Sequence[Any] = (),
    ):
        """在通用列表上多一个 warehouse_id 过滤：前端选仓库后只看该仓库的库位。"""
        filters = list(extra_filters)
        if warehouse_id is not None:
            filters.append(Location.warehouse_id == warehouse_id)
        return super().list_page(
            page=page, page_size=page_size, keyword=keyword, status=status, extra_filters=filters
        )

    def create(self, payload: LocationCreate) -> Location:
        data = payload.model_dump()
        with transaction(self.db):
            # 先确认仓库存在：不检查的话，外键会抛 1452，用户看到的是
            # "关联的数据不存在"而不是"仓库不存在：id=x"
            WarehouseRepository(self.db).get_or_404(data["warehouse_id"], "仓库")

            if self.repo.get_by_code(data["warehouse_id"], data["code"]) is not None:
                raise BizError(
                    BizCode.CONSTRAINT_CONFLICT,
                    f"该仓库下库位编码已存在：{data['code']}",
                )

            obj = Location(**data)
            self.db.add(obj)

        self.db.refresh(obj)
        return obj

    def update(self, location_id: int, payload: LocationUpdate) -> Location:
        data = payload.model_dump(exclude_unset=True)
        with transaction(self.db):
            location = self.repo.get_or_404(location_id, self.label)

            # 改库位码时，要在"同一个仓库内"重新校验唯一性
            new_code = data.get("code")
            if new_code and new_code != location.code:
                if self.repo.get_by_code(location.warehouse_id, new_code) is not None:
                    raise BizError(
                        BizCode.CONSTRAINT_CONFLICT,
                        f"该仓库下库位编码已存在：{new_code}",
                    )

            for field, value in data.items():
                setattr(location, field, value)

        self.db.refresh(location)
        return location

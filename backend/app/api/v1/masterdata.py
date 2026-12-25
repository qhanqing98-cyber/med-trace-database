"""主数据接口：供应商、客户、药品、仓库、库位的增改查。

5 类资源 × 5 个动作 = 25 个接口，但它们的**形状完全一样**：
    列表   GET    /xxx?page=&page_size=&keyword=&status=
    详情   GET    /xxx/{id}
    新增   POST   /xxx
    修改   PUT    /xxx/{id}
    启停   PATCH  /xxx/{id}/status

所以这里用"注册函数 + 每个资源声明差异"的方式，而不是抄 25 遍。
每个资源要声明的只有五件事：路径、中文名、服务类、三个出入参模型、读写权限。

为什么不做成完全自动（扫描所有服务）？因为"哪个角色能写"和"列表用什么出参"
是业务决策，必须显式写出来。显式声明 + 通用注册，是啰嗦与不可读之间的折中。
"""

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.core.response import page_data, success
from app.models.user import User
from app.schemas.common import PageQuery, StatusIn
from app.schemas.masterdata import (
    CustomerCreate,
    CustomerOut,
    CustomerUpdate,
    DrugCreate,
    DrugDetailOut,
    DrugOut,
    DrugUpdate,
    LocationCreate,
    LocationOut,
    LocationUpdate,
    SupplierCreate,
    SupplierOut,
    SupplierUpdate,
    WarehouseCreate,
    WarehouseOut,
    WarehouseUpdate,
)
from app.services.masterdata import (
    BaseMasterDataService,
    CustomerService,
    DrugService,
    LocationService,
    SupplierService,
    WarehouseService,
)

router = APIRouter(tags=["主数据"])

# 查询权限：主数据是公共字典，五个角色都能看（客户信息对仓管也有用）
READ_ROLES = ("ADMIN", "PURCHASER", "WAREHOUSE", "SALES", "QA")


# ---------------------------------------------------------------------------
# 列表的附加过滤参数：以依赖的形式声明，让路由签名保持通用
# ---------------------------------------------------------------------------
def _no_filter() -> dict[str, Any]:
    """默认没有附加过滤条件。"""
    return {}


def _location_filter(
    warehouse_id: int | None = Query(None, ge=1, description="只看该仓库下的库位"),
) -> dict[str, Any]:
    """库位特有：按仓库筛选。

    写成依赖而不是在通用路由里硬加参数，是因为只有库位需要它；
    通用路由只管把这里的返回值透传给服务层（**filters）。
    """
    return {"warehouse_id": warehouse_id}


def register_crud(
    *,
    prefix: str,
    label: str,
    service_cls: type[BaseMasterDataService],
    create_schema: type[BaseModel],
    update_schema: type[BaseModel],
    out_schema: type[BaseModel],
    write_roles: tuple[str, ...],
    detail_out: type[BaseModel] | None = None,
    list_filters: Callable[..., dict[str, Any]] = _no_filter,
) -> None:
    """为一类主数据注册五个标准接口。

    参数说明：
    - detail_out：详情出参。药品用它返回包装明细，其余资源与列表出参相同。
    - list_filters：附加查询参数的依赖函数，默认无。
    - write_roles：能执行写操作的角色。读操作的权限统一是 READ_ROLES。
    """

    # ---------------- 列表 ----------------
    @router.get(prefix, summary=f"{label}分页列表")
    def list_items(
        query: PageQuery = Depends(),
        status: int | None = Query(None, ge=0, le=1, description="1 启用 0 停用"),
        filters: dict[str, Any] = Depends(list_filters),
        db: Session = Depends(get_db),
        _: User = Depends(require_roles(*READ_ROLES)),
    ) -> dict:
        # 路由里只做三件事：拆参数、调服务、组装响应
        service = service_cls(db)
        items, total, page, page_size = service.list_page(
            page=query.page,
            page_size=query.page_size,
            keyword=query.keyword,
            status=status,
            **filters,
        )
        # 逐条转成出参模型：只输出声明过的字段，ORM 的内部属性出不去
        rows = [out_schema.model_validate(item).model_dump() for item in items]
        return success(page_data(rows, total, page, page_size))

    # ---------------- 详情 ----------------
    @router.get(prefix + "/{item_id}", summary=f"{label}详情")
    def get_item(
        item_id: int,
        db: Session = Depends(get_db),
        _: User = Depends(require_roles(*READ_ROLES)),
    ) -> dict:
        obj = service_cls(db).get(item_id)
        schema = detail_out or out_schema
        return success(schema.model_validate(obj).model_dump())

    # ---------------- 新增 ----------------
    @router.post(prefix, summary=f"新增{label}")
    def create_item(
        payload: create_schema,  # type: ignore[valid-type]
        db: Session = Depends(get_db),
        _: User = Depends(require_roles(*write_roles)),
    ) -> dict:
        obj = service_cls(db).create(payload)
        return success(out_schema.model_validate(obj).model_dump(), message=f"{label}已创建")

    # ---------------- 修改 ----------------
    @router.put(prefix + "/{item_id}", summary=f"修改{label}")
    def update_item(
        item_id: int,
        payload: update_schema,  # type: ignore[valid-type]
        db: Session = Depends(get_db),
        _: User = Depends(require_roles(*write_roles)),
    ) -> dict:
        obj = service_cls(db).update(item_id, payload)
        schema = detail_out or out_schema
        return success(schema.model_validate(obj).model_dump(), message=f"{label}已更新")

    # ---------------- 启停 ----------------
    @router.patch(prefix + "/{item_id}/status", summary=f"启用/停用{label}")
    def change_status(
        item_id: int,
        payload: StatusIn,
        db: Session = Depends(get_db),
        _: User = Depends(require_roles(*write_roles)),
    ) -> dict:
        obj = service_cls(db).set_status(item_id, payload.status)
        action = "启用" if payload.status == 1 else "停用"
        return success(out_schema.model_validate(obj).model_dump(), message=f"{label}已{action}")


# ===========================================================================
# 五类资源的差异声明
# ===========================================================================
# 为什么写操作权限按业务分工而不是全给 ADMIN？
# 采购维护供应商与药品，销售只维护客户，仓管维护仓库与库位——这正好对应
# RBAC 的初衷：权限跟着职责走，而不是"图省事全给管理员"。
register_crud(
    prefix="/suppliers",
    label="供应商",
    service_cls=SupplierService,
    create_schema=SupplierCreate,
    update_schema=SupplierUpdate,
    out_schema=SupplierOut,
    write_roles=("ADMIN", "PURCHASER"),
)

register_crud(
    prefix="/customers",
    label="客户",
    service_cls=CustomerService,
    create_schema=CustomerCreate,
    update_schema=CustomerUpdate,
    out_schema=CustomerOut,
    write_roles=("ADMIN", "SALES"),
)

register_crud(
    prefix="/drugs",
    label="药品",
    service_cls=DrugService,
    create_schema=DrugCreate,
    update_schema=DrugUpdate,
    out_schema=DrugOut,
    detail_out=DrugDetailOut,  # 详情才带包装明细
    write_roles=("ADMIN", "PURCHASER"),
)

register_crud(
    prefix="/warehouses",
    label="仓库",
    service_cls=WarehouseService,
    create_schema=WarehouseCreate,
    update_schema=WarehouseUpdate,
    out_schema=WarehouseOut,
    write_roles=("ADMIN", "WAREHOUSE"),
)

register_crud(
    prefix="/locations",
    label="库位",
    service_cls=LocationService,
    create_schema=LocationCreate,
    update_schema=LocationUpdate,
    out_schema=LocationOut,
    write_roles=("ADMIN", "WAREHOUSE"),
    list_filters=_location_filter,
)

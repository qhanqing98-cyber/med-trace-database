"""主数据的出入参。

三条约定贯穿全文件：

1. **Create 与 Update 分开**。Create 里必填的就是必填；Update 里全字段可选，
   配合 `model_dump(exclude_unset=True)` 拿到"用户真正传了的字段"。
   共用一个模型的话，要么更新时被迫全量提交，要么"清空联系人"这种操作
   无法与"不改联系人"区分开。

2. **extra="forbid"**。前端多传一个不认识的字段（比如驼峰写法的 userName）
   会直接报 1001，而不是被静默忽略、让人对着"改了没生效"排查半天。

3. **列表出参 ≠ 详情出参**。列表不需要包装明细，如果列表也返回 packs，
   100 条药品会触发 100 次额外查询（N+1）。所以 DrugOut 不含 packs，
   DrugDetailOut 才含——结构差异本身就说明了加载策略。
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# 与 DDL 里的 CHECK 约束保持一致，提前在入参层拦截非法值
SettleType = Literal["CASH", "CREDIT"]
WarehouseType = Literal["MAIN", "RETURN", "QUARANTINE"]


class _StrictModel(BaseModel):
    """所有写模型（Create/Update）的父类：拒绝未知字段。"""

    model_config = ConfigDict(extra="forbid")


class _OutModel(BaseModel):
    """所有出参的父类：允许从 ORM 对象直接构造。"""

    model_config = ConfigDict(from_attributes=True)


# ===========================================================================
# 供应商
# ===========================================================================
class SupplierCreate(_StrictModel):
    code: str = Field(..., min_length=1, max_length=32, description="供应商编码，唯一")
    name: str = Field(..., min_length=1, max_length=128, description="供应商名称")
    contact: str | None = Field(None, max_length=50, description="联系人")
    phone: str | None = Field(None, max_length=32, description="联系电话")
    address: str | None = Field(None, max_length=255, description="地址")
    status: Literal[0, 1] = Field(1, description="1 合作中 0 停用")


class SupplierUpdate(_StrictModel):
    """全部可选。只改传了的字段，没传的保持原值。"""

    name: str | None = Field(None, min_length=1, max_length=128)
    contact: str | None = Field(None, max_length=50)
    phone: str | None = Field(None, max_length=32)
    address: str | None = Field(None, max_length=255)
    status: Literal[0, 1] | None = None
    # 故意不允许改 code：编码被历史单据引用，改了等于让旧单据指向不明的供应商


class SupplierOut(_OutModel):
    id: int
    code: str
    name: str
    contact: str | None
    phone: str | None
    address: str | None
    status: int
    created_at: datetime


# ===========================================================================
# 客户
# ===========================================================================
class CustomerCreate(_StrictModel):
    code: str = Field(..., min_length=1, max_length=32, description="客户编码，唯一")
    name: str = Field(..., min_length=1, max_length=128, description="客户名称")
    contact: str | None = Field(None, max_length=50)
    phone: str | None = Field(None, max_length=32)
    address: str | None = Field(None, max_length=255)
    settle_type: SettleType = Field("CREDIT", description="CASH 现结 / CREDIT 账期")
    status: Literal[0, 1] = 1


class CustomerUpdate(_StrictModel):
    name: str | None = Field(None, min_length=1, max_length=128)
    contact: str | None = Field(None, max_length=50)
    phone: str | None = Field(None, max_length=32)
    address: str | None = Field(None, max_length=255)
    settle_type: SettleType | None = None
    status: Literal[0, 1] | None = None


class CustomerOut(_OutModel):
    id: int
    code: str
    name: str
    contact: str | None
    phone: str | None
    address: str | None
    settle_type: str
    status: int
    created_at: datetime


# ===========================================================================
# 药品包装
# ===========================================================================
class DrugPackIn(_StrictModel):
    pack_unit: str = Field(..., min_length=1, max_length=16, description="包装单位，如 盒/箱")
    # gt=0：DDL 里有 CHECK (factor > 0)，这里提前拦；decimal_places 限制小数位
    factor: Decimal = Field(..., gt=0, max_digits=14, decimal_places=3, description="1 包装 = factor 基本单位")
    is_purchase_default: Literal[0, 1] = 0


class DrugPackOut(_OutModel):
    id: int
    pack_unit: str
    factor: Decimal
    is_purchase_default: int


# ===========================================================================
# 药品
# ===========================================================================
class DrugCreate(_StrictModel):
    code: str = Field(..., min_length=1, max_length=32, description="药品编码，唯一")
    generic_name: str = Field(..., min_length=1, max_length=128, description="通用名")
    trade_name: str | None = Field(None, max_length=128, description="商品名")
    spec: str = Field(..., min_length=1, max_length=64, description="规格")
    dosage_form: str = Field(..., min_length=1, max_length=32, description="剂型")
    manufacturer: str = Field(..., min_length=1, max_length=128, description="生产企业")
    base_unit: str = Field(..., min_length=1, max_length=16, description="基本单位（库存计量）")
    storage_condition: str = Field("常温", max_length=64, description="储存条件")
    is_prescription: Literal[0, 1] = 0
    status: Literal[0, 1] = 1
    packs: list[DrugPackIn] = Field(default_factory=list, description="包装换算，至少包含基本单位")

    @model_validator(mode="after")
    def _check_base_unit(self) -> "DrugCreate":
        """跨字段校验：包装列表必须含基本单位，且系数为 1。

        为什么必须校验？库存只按基本单位记账。如果包装里没有"1 盒 = 1 盒"这条，
        入库时就无法把整箱折算成基本单位，后面所有数量都对不上。
        这类"两个字段之间有约束"的规则，Pydantic 的 model_validator 正好合适
        （单字段约束用 Field，跨字段用 validator）。
        """
        matched = [p for p in self.packs if p.pack_unit == self.base_unit]
        if not matched:
            raise ValueError(f"包装列表必须包含基本单位「{self.base_unit}」及其换算系数 1")
        if matched[0].factor != 1:
            raise ValueError(f"基本单位「{self.base_unit}」的换算系数必须为 1")
        return self


class DrugUpdate(_StrictModel):
    """packs 传了才替换，不传则保持原样。

    这里不做"增量改某个包装"——包装是整体换算关系，
    拆开改容易出现"箱=200 但缺了盒=1"的中间状态，直接整体替换最安全。
    """

    generic_name: str | None = Field(None, min_length=1, max_length=128)
    trade_name: str | None = Field(None, max_length=128)
    spec: str | None = Field(None, min_length=1, max_length=64)
    dosage_form: str | None = Field(None, min_length=1, max_length=32)
    manufacturer: str | None = Field(None, min_length=1, max_length=128)
    storage_condition: str | None = Field(None, max_length=64)
    is_prescription: Literal[0, 1] | None = None
    status: Literal[0, 1] | None = None
    packs: list[DrugPackIn] | None = Field(None, description="传则整体替换包装列表")


class DrugOut(_OutModel):
    """列表用：不含包装明细，避免 N+1。"""

    id: int
    code: str
    generic_name: str
    trade_name: str | None
    spec: str
    dosage_form: str
    manufacturer: str
    base_unit: str
    storage_condition: str
    is_prescription: int
    status: int
    created_at: datetime
    updated_at: datetime


class DrugDetailOut(DrugOut):
    """详情用：带包装明细。调用方必须已用 selectinload 预取 packs。"""

    packs: list[DrugPackOut]


# ===========================================================================
# 仓库与库位
# ===========================================================================
class WarehouseCreate(_StrictModel):
    code: str = Field(..., min_length=1, max_length=32, description="仓库编码，唯一")
    name: str = Field(..., min_length=1, max_length=64, description="仓库名称")
    wtype: WarehouseType = Field("MAIN", description="MAIN 主仓 / RETURN 退货仓 / QUARANTINE 隔离仓")
    status: Literal[0, 1] = 1


class WarehouseUpdate(_StrictModel):
    name: str | None = Field(None, min_length=1, max_length=64)
    wtype: WarehouseType | None = None
    status: Literal[0, 1] | None = None


class WarehouseOut(_OutModel):
    # warehouse 表没有 created_at / updated_at（见 02_masterdata.sql），出参也不能有
    id: int
    code: str
    name: str
    wtype: str
    status: int


class LocationCreate(_StrictModel):
    warehouse_id: int = Field(..., ge=1, description="所属仓库 id")
    code: str = Field(..., min_length=1, max_length=32, description="库位码，同一仓库内唯一")
    name: str = Field(..., min_length=1, max_length=64, description="库位名称")
    status: Literal[0, 1] = 1


class LocationUpdate(_StrictModel):
    """warehouse_id 不可改：库位换仓库等于把库存搬到另一个仓库，必须走调拨而不是改档案。"""

    code: str | None = Field(None, min_length=1, max_length=32)
    name: str | None = Field(None, min_length=1, max_length=64)
    status: Literal[0, 1] | None = None


class LocationOut(_OutModel):
    id: int
    warehouse_id: int
    code: str
    name: str
    status: int

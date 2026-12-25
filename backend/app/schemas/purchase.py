"""采购订单的出入参，对照 db/04_purchase.sql。

三处口径必须在这里说清楚，否则前端一定会把单位弄反：

1. **入参的 qty / unit_price 是"按录入包装单位"计的**。
   采购员习惯按箱报价（"2 箱，每箱 1200 元"），所以入参保持这个习惯；
   服务层负责换算成基本单位：qty_base = qty × factor，unit_cost = unit_price ÷ factor。
   库里（明细表的 qty / unit_cost）永远只有基本单位一套口径。

2. **单号、金额、快照字段都不在入参里**：单号由服务端生成，金额按明细汇总，
   药品名/规格/单位由服务端从主数据抄一份——前端传了也不算数，
   这是"单据是历史凭证"的底线。

3. **出参与表结构一一对应**：明细行的 qty 是基本单位数量、arrived_qty 是累计
   到货量，前端展示时要按 factor 折算回包装单位，否则用户会看到"买了 2 箱，
   显示 200 盒"的困惑——但这是展示层的事，接口只给事实。
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.schemas.common import OutModel, StrictModel

# 与 DDL 的 CHECK 约束一致；查询参数也用它，非法状态在入参层就报 1001
PurchaseStatus = Literal["DRAFT", "SUBMITTED", "PARTIAL", "RECEIVED", "CLOSED", "CANCELLED"]


# ===========================================================================
# 入参
# ===========================================================================
class PurchaseItemIn(StrictModel):
    """采购明细行（下单时的一行）。

    同一药品可以出现多行：不同批次议价、不同交期都会拆行，
    所以这里**不做**"药品去重"校验，去重反而会让正常业务下不了单。
    """

    drug_id: int = Field(..., ge=1, description="药品 id")
    pack_unit: str | None = Field(
        None,
        max_length=16,
        description="录入包装单位。不传表示按基本单位；传了必须与该药品的包装一致",
    )
    qty: Decimal = Field(
        ...,
        gt=0,
        max_digits=14,
        decimal_places=3,
        description="按 pack_unit 计的数量（服务层换算成基本单位）",
    )
    unit_price: Decimal = Field(
        ...,
        ge=0,
        max_digits=14,
        decimal_places=4,
        description="按 pack_unit 计的单价",
    )
    remark: str | None = Field(None, max_length=255)


class PurchaseOrderCreate(StrictModel):
    """新建采购单：单头 + 至少一行明细。"""

    supplier_id: int = Field(..., ge=1, description="供应商 id")
    remark: str | None = Field(None, max_length=255)
    items: list[PurchaseItemIn] = Field(..., min_length=1, description="至少一行明细")


# ===========================================================================
# 出参
# ===========================================================================
class PurchaseItemOut(OutModel):
    id: int
    drug_id: int
    # 快照字段：下单当刻的药品名/规格/单位，之后主数据改名也不变
    drug_name: str
    drug_spec: str
    base_unit: str
    pack_unit: str | None
    factor: Decimal
    qty: Decimal  # 基本单位数量
    unit_price: Decimal  # 包装单位单价（快照）
    unit_cost: Decimal  # 基本单位成本
    amount: Decimal
    arrived_qty: Decimal  # 累计到货量（基本单位）
    remark: str | None


class PurchaseOrderOut(OutModel):
    """列表用：不含明细，避免 N+1。"""

    id: int
    order_no: str
    supplier_id: int
    status: str
    total_amount: Decimal
    remark: str | None
    created_by: int
    created_at: datetime
    updated_at: datetime


class PurchaseOrderDetailOut(PurchaseOrderOut):
    """详情用：带明细。调用方必须已用 selectinload(PurchaseOrder.items) 预取。"""

    items: list[PurchaseItemOut]

"""销售订单、出库单与 FEFO 候选的出入参，对照 db/07_sales.sql。

三处口径与采购侧不同，写清楚才不会用错：

1. **销售明细必须带 batch_id**（DDL 是 NOT NULL）。这不是接口设计自由度，
   而是"批次追溯"的硬要求：卖出去的货要能追到批号，所以下单当刻就要定批次。
   也正因为如此，候选批次接口只能按**药品**查（下单前还不知道订单号），
   不能挂在某一张销售单下面。

2. **金额由服务端算**：amount = qty × unit_price（都是基本单位口径），
   保留 2 位；total_amount = Σ amount。前端传了也不算数。

3. **出库入参只说"拣哪条销售明细、从哪个库位、拣多少"**：
   批次由销售明细带出，成本由服务端从批次快照抄一份，
   数量与库位的最终校验留到确认那一刻（行锁扣减）。
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.schemas.common import OutModel, StrictModel

# 与 DDL 的 CHECK 约束一致；查询参数也用它，非法状态在入参层就报 1001
SalesStatus = Literal["NEW", "ALLOCATED", "PARTIAL", "SHIPPED", "CLOSED", "CANCELLED"]
DeliveryStatus = Literal["DRAFT", "CONFIRMED", "CANCELLED"]


# ===========================================================================
# 销售订单
# ===========================================================================
class SalesItemIn(StrictModel):
    """销售明细行：一个药品 + 一个批次。

    同一药品可以拆多行（不同批次各有库存），所以这里不做药品去重。
    """

    drug_id: int = Field(..., ge=1, description="药品 id")
    batch_id: int = Field(..., ge=1, description="指定批次（追溯最小单元）")
    qty: Decimal = Field(
        ...,
        gt=0,
        max_digits=14,
        decimal_places=3,
        description="销售数量（基本单位；库存只有这一套口径）",
    )
    unit_price: Decimal = Field(
        ...,
        ge=0,
        max_digits=14,
        decimal_places=4,
        description="销售单价（基本单位）",
    )
    location_id: int | None = Field(
        None, ge=1, description="预指定发货库位；不传则出库时再定"
    )


class SalesOrderCreate(StrictModel):
    """新建销售单（草稿 NEW）：单头 + 至少一行明细。"""

    customer_id: int = Field(..., ge=1, description="客户 id")
    remark: str | None = Field(None, max_length=255)
    items: list[SalesItemIn] = Field(..., min_length=1, description="至少一行明细")


class SalesItemOut(OutModel):
    id: int
    so_id: int
    drug_id: int
    batch_id: int
    location_id: int | None
    # 快照字段：下单当刻的药品名/规格/单位，之后主数据改名也不变
    drug_name: str
    drug_spec: str
    base_unit: str
    qty: Decimal
    unit_price: Decimal
    amount: Decimal
    shipped_qty: Decimal  # 累计发货量
    returned_qty: Decimal  # 累计退货量（P5 推进）


class SalesOrderOut(OutModel):
    """列表用：不含明细，避免 N+1。"""

    id: int
    order_no: str
    customer_id: int
    status: str
    total_amount: Decimal
    remark: str | None
    created_by: int
    created_at: datetime
    updated_at: datetime


class SalesOrderDetailOut(SalesOrderOut):
    """详情用：带明细。调用方必须已用 selectinload(SalesOrder.items) 预取。"""

    items: list[SalesItemOut]


# ===========================================================================
# FEFO 候选
# ===========================================================================
class CandidateOut(OutModel):
    """一个可售批次（跨库位汇总的读模型）。

    为什么不按 (批次 × 库位) 一行？下单时用户关心的是"这批货总共还能卖多少"；
    具体从哪个库位拣，是出库时仓管的事（可用 /inventory/batches?batch_id= 看分布）。
    行里同时给出三个数量，正好解释"为什么可卖量比台账少"：

        qty_available  台账可售量（该批次所有库位合计）
        qty_allocated  已被其它未发完的销售单占用（ALLOCATED / PARTIAL）
        qty_sellable   还能承诺给新订单的量 = max(0, 可售 − 已分配)

    is_expiring 由服务端按 sys_config.expiring_days 判断，前端只负责上色：
    临期提示若放前端算，用户改系统时间就能把临期批次"变"成不临期。
    """

    batch_id: int
    batch_no: str
    drug_id: int
    drug_code: str
    drug_name: str
    spec: str
    base_unit: str
    expiry_date: date
    days_to_expiry: int
    is_expiring: bool
    qty_available: Decimal
    qty_allocated: Decimal
    qty_sellable: Decimal
    unit_cost: Decimal


# ===========================================================================
# 出库单
# ===========================================================================
class DeliveryItemIn(StrictModel):
    """出库明细行：拣哪条销售明细、从哪个库位、拣多少。

    batch_id 不在这里传：它由销售明细决定（下单就定死了），
    出库只允许"少发/分批发"，不允许"换一批货发"——换了就断追溯链。
    """

    so_item_id: int = Field(..., ge=1, description="对应销售明细")
    location_id: int = Field(..., ge=1, description="实际拣货库位")
    qty: Decimal = Field(
        ...,
        gt=0,
        max_digits=14,
        decimal_places=3,
        description="本次出库数量（基本单位）",
    )


class DeliverPayload(StrictModel):
    """出库明细（不含销售单 id）：一张销售单可以开多次出库。"""

    shipped_at: datetime | None = Field(None, description="发货时间，不传取当前时间")
    remark: str | None = Field(None, max_length=255)
    items: list[DeliveryItemIn] = Field(..., min_length=1, description="至少一行明细")


class DeliveryCreate(DeliverPayload):
    """新建出库草稿：指定哪张销售单。"""

    so_id: int = Field(..., ge=1, description="所属销售单")


class DeliveryItemOut(OutModel):
    id: int
    delivery_id: int
    so_item_id: int
    batch_id: int
    location_id: int
    qty: Decimal
    unit_cost: Decimal


class DeliveryOut(OutModel):
    """列表用：不含明细。"""

    id: int
    delivery_no: str
    so_id: int
    status: str
    operator_id: int
    shipped_at: datetime | None
    remark: str | None


class DeliveryDetailOut(DeliveryOut):
    """详情用：带明细。调用方必须已用 selectinload(Delivery.items) 预取。"""

    items: list[DeliveryItemOut]

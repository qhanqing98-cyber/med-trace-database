"""退货与质检的出入参，对照 db/08_return.sql。

只有两个入参，刻意做得很少：

- `SalesReturnCreate`：指明**原销售明细** + 数量 + 库位 + 原因。
  批次、客户、单价都不让前端传——它们由原销售明细唯一决定。
  让前端传，就等于允许"退一批没卖过的货"，追溯立刻断掉。

- `ReturnInspectIn`：质检结论 + 说明。
  结论只有 PASS / FAIL 两种，不存在"部分合格"：一笔退货就是同一批号、
  同一库位的同一种货，要么能回可售，要么隔离处置。

出参把质检四列一起带出：前端一个表格就能显示"待检/合格/不合格 + 谁判的 + 为什么"，
不需要再去查质检表（本来也没有这张表）。
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.schemas.common import OutModel, StrictModel

# 与 DDL 的 ck_sr_status 一致
ReturnStatus = Literal["PENDING_QC", "PASSED", "REJECTED", "CLOSED"]
QcResult = Literal["PASS", "FAIL"]


class SalesReturnCreate(StrictModel):
    """登记一笔退货（PENDING_QC，货进冻结）。"""

    so_item_id: int = Field(..., ge=1, description="原销售明细 id")
    qty: Decimal = Field(
        ...,
        gt=0,
        max_digits=14,
        decimal_places=3,
        description="退货数量（基本单位），不得超过该明细的未退量",
    )
    location_id: int | None = Field(
        None,
        ge=1,
        description="退回入库库位；不传则用原销售明细的库位，再退化为最近一次出库库位",
    )
    reason: str = Field(
        ..., min_length=1, max_length=255, description="退货原因，必须写明"
    )


class ReturnInspectIn(StrictModel):
    """质检裁决。

    qc_conclusion 在判不合格时**必须写明原因**（DDL 注释也这么要求），
    所以服务层会在 FAIL 且说明为空时报 1001——质检结论要能解释给客户和监管。
    """

    qc_result: QcResult = Field(..., description="PASS 合格 / FAIL 不合格")
    qc_conclusion: str | None = Field(None, max_length=255, description="质检说明")


class SalesReturnOut(OutModel):
    """退货单出参（含质检四列）。"""

    id: int
    return_no: str
    so_id: int
    so_item_id: int
    customer_id: int
    batch_id: int
    location_id: int
    qty: Decimal
    unit_price: Decimal
    amount: Decimal
    reason: str
    status: str
    created_by: int
    created_at: datetime
    qc_result: str | None
    qc_conclusion: str | None
    qc_operator_id: int | None
    qc_at: datetime | None

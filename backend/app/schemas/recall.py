"""召回与通知单的出入参，对照 db/09_recall.sql。

四个写接口对应召回的四个动作，入参刻意都不让前端传"数量上限、金额、批次"：

- `RecallCreate`：只需要批次 + 原因 + 级别。冻结多少、通知谁、各客户已购多少，
  全部由服务端沿"库存 / 销售记录"算出来——让前端传这些，等于让操作员
  自己决定召回范围，这是质量事故里最不该有的自由度。

- `RecallReturnIn`：客户 + 退回数量（+ 可选库位）。库位不传就进隔离区，
  因为召回的货绝不能回可售区。

- `RecallDisposeIn`：客户 + 处置方式（+ 可选数量）。数量不传默认处置全部
  未处置的退回量；分次处置时传多少就处置多少。

出参把通知单嵌在召回详情里：一张表看完"谁被通知、退了多少、处置了没有"，
这正是把三段合到一张表的目的。
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.schemas.common import OutModel, StrictModel

# 与 DDL 的 CHECK 约束一致
RecallLevel = Literal["LEVEL1", "LEVEL2", "LEVEL3"]
RecallStatus = Literal["INITIATED", "NOTIFYING", "RETURNING", "CLOSED", "CANCELLED"]
ConfirmStatus = Literal["PENDING", "CONFIRMED", "UNREACHABLE"]
DisposeMethod = Literal["DESTROY", "RETURN_SUPPLIER", "RELEASE"]


class RecallCreate(StrictModel):
    """发起召回：批次是唯一范围。"""

    batch_id: int = Field(..., ge=1, description="召回批次")
    reason: str = Field(..., min_length=1, max_length=255, description="召回原因")
    level: RecallLevel = Field("LEVEL3", description="LEVEL1 最严重 / LEVEL3 一般")


class RecallReturnIn(StrictModel):
    """登记客户退回。"""

    customer_id: int = Field(..., ge=1, description="退回的客户")
    qty: Decimal = Field(
        ...,
        gt=0,
        max_digits=14,
        decimal_places=3,
        description="退回数量，不得超过该客户的通知数量",
    )
    location_id: int | None = Field(
        None, ge=1, description="退回入库库位；不传则进隔离区默认库位"
    )
    remark: str | None = Field(None, max_length=255)


class RecallDisposeIn(StrictModel):
    """处置退回的货。"""

    customer_id: int = Field(..., ge=1, description="对哪条通知单做处置")
    method: DisposeMethod = Field(..., description="DESTROY / RETURN_SUPPLIER / RELEASE")
    qty: Decimal | None = Field(
        None,
        gt=0,
        max_digits=14,
        decimal_places=3,
        description="处置数量；不传默认处置全部未处置的退回量",
    )
    remark: str | None = Field(None, max_length=255)


class RecallNoticeOut(OutModel):
    """通知单：通知 → 退回 → 处置三段的状态都在这一行。"""

    id: int
    recall_id: int
    customer_id: int
    notified_qty: Decimal
    notified_at: datetime
    confirm_status: str
    returned_qty: Decimal
    return_location_id: int | None
    returned_at: datetime | None
    dispose_method: str | None
    disposed_qty: Decimal
    disposed_at: datetime | None
    dispose_operator_id: int | None
    remark: str | None
    created_at: datetime
    updated_at: datetime


class RecallOut(OutModel):
    """列表用：不含通知单。"""

    id: int
    recall_no: str
    batch_id: int
    reason: str
    level: str
    status: str
    created_by: int
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None


class RecallDetailOut(RecallOut):
    """详情用：带通知单列表。调用方必须已用 selectinload(Recall.notices) 预取。"""

    notices: list[RecallNoticeOut]

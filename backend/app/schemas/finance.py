"""应收与收款的出入参，对照 db/10_finance.sql。

应收是**由出库自动生成**的，所以这里没有"新建应收"的入参——
开一个手填应收的接口，等于让"货发了账没记"重新变成可能。
本文件只有两类入参：
- 收款单（ReceiptIn）：金额、方式、到账时间；
- 查询参数（应收列表的筛选）。

收款为什么不做成"直接改应收的已收金额"？
因为已收金额必须等于收款单之和（T10 的对账①）。只改应收头而不留收款凭证，
钱是从哪来的就说不清了。所以收钱永远是"追加一条收款 + 在同一事务里推进应收头"。

一个边界要记住：收款金额不得超过"应收 − 已收"。
数据库的 ck_ar_received 会在 UPDATE 时拦，服务层先在入参阶段给出更清楚的话术。
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.schemas.common import OutModel, StrictModel

# 与 DDL 的 CHECK 约束一致
ReceivableStatus = Literal["UNPAID", "PARTIAL", "SETTLED", "CANCELLED"]
ReceiptMethod = Literal["CASH", "TRANSFER", "CHECK", "OTHER"]


class ReceivableOut(OutModel):
    """应收行：金额是退货冲减后的净额，状态必须与金额自洽。"""

    id: int
    receivable_no: str
    customer_id: int
    source_type: str
    source_id: int
    amount: Decimal
    received_amount: Decimal
    status: str
    due_date: date | None
    remark: str | None
    created_at: datetime
    updated_at: datetime


class ReceiptIn(StrictModel):
    """登记一笔收款。

    amount 用 decimal_places=2：应收是 14,2，收款多给小数位只会出现
    "收了 0.001 元"这种对不平的账。
    """

    amount: Decimal = Field(
        ...,
        gt=0,
        max_digits=14,
        decimal_places=2,
        description="本次收款金额（不得超过应收余额）",
    )
    method: ReceiptMethod = Field("TRANSFER", description="CASH/TRANSFER/CHECK/OTHER")
    received_at: datetime | None = Field(None, description="到账时间，不传取当前时间")
    remark: str | None = Field(None, max_length=255)


class ReceiptOut(OutModel):
    id: int
    receipt_no: str
    receivable_id: int
    amount: Decimal
    method: str
    received_at: datetime
    operator_id: int
    remark: str | None
    created_at: datetime

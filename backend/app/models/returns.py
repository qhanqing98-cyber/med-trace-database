"""销售退货（`sales_return`）的 ORM 映射，对照 db/08_return.sql。

这张表有两个"不像明细表"的地方，正好是退货业务的本质：

1. **一行就是一整单**：一次退货只退一条销售明细上的货，不做"退货单头 +
   多行明细"。因为退货的校验单位就是"原销售明细的已发量 − 已退量"，
   再把数量拆到多行只会让累计校验多一层。所以这里没有 return_item。

2. **质检结论不单建表，而是并进退货行的四列**
   （qc_result / qc_conclusion / qc_operator_id / qc_at）。
   质检的对象永远是"这一笔退回的货"，一对一；单建表只会多一次 JOIN 和
   一次"有可能没有质检记录"的空值分支。

DDL 里那条 `ck_sr_qc_state` 是这张表最值得讲的地方：它把"状态"和"质检结论"
绑成互斥且完备的组合，并显式判 `IS NOT NULL`，避免三值逻辑把脏数据放行
（`status='PASSED'` 且 `qc_result` 为空时必须被拒绝，而不是因为 UNKNOWN 通过）。
ORM 只负责映射列，这条规则由数据库兜底、服务层提前给出人话提示。
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin


class SalesReturn(Base, CreatedAtMixin):
    """销售退货单（含质检裁决）。"""

    __tablename__ = "sales_return"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    # 单号由服务端生成（SR + 日期 + 当日流水），唯一键兜底
    return_no: Mapped[str] = mapped_column(String(32), unique=True, comment="退货单号")
    # 受控冗余：so_id 可以由 so_item_id 推出，但按单查退货（"这张单退了几次"）
    # 用 so_id 直接过滤比 JOIN 更直观，也避免服务层每次都要先查明细
    so_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sales_order.id"), comment="原销售单"
    )
    so_item_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("sales_order_item.id"),
        comment="原销售明细（退货上限的依据）",
    )
    customer_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("customer.id"), comment="客户"
    )
    # 退回批次必须与原销售明细一致——换批次就等于换了货，追溯链会断
    batch_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("batch.id"), comment="退回批次"
    )
    location_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("location.id"), comment="退回入库库位"
    )

    qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), comment="退货数量（基本单位）")
    # 原销售单价快照：冲减应收与计算退货金额都用它，不跟随商品现价
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), comment="原销售单价")
    # DDL: ABS(amount - qty * unit_price) < 0.01，金额不接受前端传入
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), comment="退货金额")
    reason: Mapped[str] = mapped_column(String(255), comment="退货原因")

    # PENDING_QC 待检 → PASSED 合格 / REJECTED 不合格 → CLOSED 已结案
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING_QC", comment="PENDING_QC/PASSED/REJECTED/CLOSED"
    )
    created_by: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="登记人"
    )

    # ---- 质检四列：裁决后必须同时有值（DDL 的 ck_sr_qc_state 兜底） ----
    qc_result: Mapped[str | None] = mapped_column(
        String(10), comment="质检结论 PASS/FAIL，空表示未裁决"
    )
    qc_conclusion: Mapped[str | None] = mapped_column(
        String(255), comment="质检说明"
    )
    qc_operator_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="质检人"
    )
    qc_at: Mapped[datetime | None] = mapped_column(DateTime, comment="质检时间")

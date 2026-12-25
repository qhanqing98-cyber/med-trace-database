"""批次召回（`recall` / `recall_notice`）的 ORM 映射，对照 db/09_recall.sql。

两张表的关系不是普通的"主表 + 明细"，而是**主表 + 每个客户一条闭环记录**：

    recall（一次召回，按批次发起）
      └─ recall_notice（客户 A 的通知/退回/处置）  ← UK(recall_id, customer_id)
      └─ recall_notice（客户 B 的通知/退回/处置）

一张通知单同时承载三个阶段，是因为它们和"这个客户"是严格 1:1：
通知他 → 他退回多少 → 我们怎么处置。拆成三张表后，
"还有哪个客户没处置完"要 JOIN 三次才知道；合成一行后一眼可见。
代价是列可空，DDL 用 `ck_rn_return_pair` / `ck_rn_dispose_pair` 两条成对 CHECK
兜住"有量必有时间/库位/处置人"，不允许半截数据。

两个"不可逆"的时间点，模型上也要能看出来：
- `notified_qty` 是**召回发起那一刻**该客户该批次的已购量，落库后不再变；
  它既是退回上限，也冻结了本次召回的可退口径（之后的新销售不算进来）。
- `notified_at` / `returned_at` / `disposed_at` 三个时间各自独立，
  因为"通知了、还没退""退了、还没处置"都是真实的中间状态。

时间列：两张表都有 created_at + updated_at，套 TimestampMixin。
recall 另有 closed_at：DDL 要求"关闭/取消必须有时间，进行中必须没有"，
所以它是可空列，由服务层在状态迁移时同时写入。
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class Recall(Base, TimestampMixin):
    """批次召回单：以批次为最小召回范围。"""

    __tablename__ = "recall"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    # 单号：RCL + 日期 + 当日流水（与 DDL 演示数据 RCL20260101 同格式）
    recall_no: Mapped[str] = mapped_column(String(32), unique=True, comment="召回单号")
    batch_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("batch.id"), comment="召回批次"
    )
    reason: Mapped[str] = mapped_column(String(255), comment="召回原因")
    # 级别影响处置时限与通知方式；DDL 用 CHECK 限定三档
    level: Mapped[str] = mapped_column(
        String(10), default="LEVEL3", comment="LEVEL1/LEVEL2/LEVEL3"
    )
    # INITIATED 已发起 → NOTIFYING 通知中 → RETURNING 退回中 → CLOSED；INITIATED → CANCELLED
    status: Mapped[str] = mapped_column(
        String(20),
        default="INITIATED",
        comment="INITIATED/NOTIFYING/RETURNING/CLOSED/CANCELLED",
    )
    created_by: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="发起人"
    )
    # 关闭/取消时间：与状态成对（ck_recall_closed）
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, comment="关闭时间")

    # 一对多：一张召回对该批次买过的每个客户各生成一条通知
    notices: Mapped[list["RecallNotice"]] = relationship(back_populates="recall")


class RecallNotice(Base, TimestampMixin):
    """召回通知单：一个客户在一次召回中的"通知 → 退回 → 处置"闭环。"""

    __tablename__ = "recall_notice"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    recall_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("recall.id", ondelete="CASCADE"),
        comment="所属召回单",
    )
    customer_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("customer.id"), comment="被通知客户"
    )

    # ---- 通知 ----
    # 该客户该批次的已购量，召回发起时冻结为可退上限；DDL 要求 > 0
    notified_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), comment="通知数量 = 该客户该批次已购量"
    )
    notified_at: Mapped[datetime] = mapped_column(DateTime, comment="通知时间")
    confirm_status: Mapped[str] = mapped_column(
        String(20), default="PENDING", comment="PENDING/CONFIRMED/UNREACHABLE"
    )

    # ---- 退回（成对约束：有量必有库位与时间） ----
    returned_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("0.000"), comment="实际退回数量"
    )
    return_location_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("location.id"), comment="退回入库库位（隔离区）"
    )
    returned_at: Mapped[datetime | None] = mapped_column(DateTime, comment="退回登记时间")

    # ---- 处置（成对约束：有量必有方式、时间、处置人） ----
    dispose_method: Mapped[str | None] = mapped_column(
        String(20), comment="DESTROY/RETURN_SUPPLIER/RELEASE"
    )
    disposed_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("0.000"), comment="已处置数量"
    )
    disposed_at: Mapped[datetime | None] = mapped_column(DateTime, comment="处置时间")
    dispose_operator_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="处置人"
    )
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")

    recall: Mapped["Recall"] = relationship(back_populates="notices")

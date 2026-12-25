"""应收与收款（receivable / receipt）的 ORM 映射，对照 db/10_finance.sql。

这两张表是"业财一体"的落点：
- 出库确认（P4）→ 自动生成一条应收。客户欠多少，不是财务手填的，
  而是由"发了多少货"算出来的，从源头杜绝"货发了账没记"。
- 收钱（P4/P7）→ 追加一条收款，并把应收的 received_amount 推进、
  状态改成 PARTIAL / SETTLED。收款只追加不修改，改的是应收头。

三条数据库层面的硬约束，写进注释是因为它们会直接决定服务层怎么写：

1. `uk_ar_source (source_type, source_id)`：一张出库单只能生成一条应收。
   出库接口被重复点击/重试时，第二次插入直接撞 1062（翻译成 4001），
   服务层捕获后返回首次结果——这就是幂等，不依赖应用层"先查再插"。
2. `ck_ar_received`：`0 <= received_amount <= amount`。
   已收款后再退货冲减，若冲减让"应收 < 已收"，数据库直接拒绝，
   逼迫业务走退款流程，而不是把应收悄悄改成负数。
3. `ck_ar_state`：状态必须与金额自洽。
   特别记一条容易踩的：SETTLED 要求 `amount > 0`——所以"0 元应收"不能标已结清，
   出库金额为 0 的单据（赠药）应走 CANCELLED 或手工调整，不要生成 0 元应收。

时间列：两张表都有 created_at + updated_at，套 TimestampMixin。
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Receivable(Base, TimestampMixin):
    """应收账款。由出库确认自动生成，退货裁决后按原单价冲减金额。"""

    __tablename__ = "receivable"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    # 应收单号：RE + 日期 + 当日流水（AR 已给到货单用，避免两个 AR 互相干扰）
    receivable_no: Mapped[str] = mapped_column(String(32), unique=True, comment="应收单号")
    customer_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("customer.id"), comment="客户"
    )
    # 多态来源：DELIVERY（出库应收）/ MANUAL（手工调整）。
    # 故意不建外键——一张表引用两种来源时，外键表达不了，改用
    # (source_type, source_id) 唯一键 + 服务层约定来保证"有来源、不重复"。
    source_type: Mapped[str] = mapped_column(
        String(20), default="DELIVERY", comment="DELIVERY/MANUAL"
    )
    source_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), comment="来源单据 ID")
    # 净额：出库金额 − 退货冲减金额。冲减直接改这一列（见 T10 自检题 Q2）
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), comment="应收金额（净额）")
    # 已收金额 = 该应收下所有收款单金额之和，由服务层在同一事务里推进
    received_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=Decimal("0.00"), comment="已收金额"
    )
    # UNPAID 未收 / PARTIAL 部分收 / SETTLED 已结清 / CANCELLED 已作废
    status: Mapped[str] = mapped_column(
        String(20), default="UNPAID", comment="UNPAID/PARTIAL/SETTLED/CANCELLED"
    )
    # 到期日：账期客户 = 出库日 + 账期天数。DDL 的 customer 表没有账期字段，
    # 所以这里先留可空，由服务层按参数（sys_config 或接口入参）计算后写入。
    due_date: Mapped[date | None] = mapped_column(Date, comment="到期日")
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")


class Receipt(Base, TimestampMixin):
    """收款单：一张应收可分次收款，只追加、不修改、不删除。

    与库存流水同理——收款的原始凭证能改就等于没有账。
    需要更正只能再开一张冲红/退款单，而不是 UPDATE 这一行。
    """

    __tablename__ = "receipt"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    receipt_no: Mapped[str] = mapped_column(String(32), unique=True, comment="收款单号")
    # 外键指向应收：收款必须挂在某一条应收下面，不允许"无主收款"
    receivable_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("receivable.id"), comment="对应应收单"
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), comment="本次收款金额")
    # 收款方式：CASH 现金 / TRANSFER 转账 / CHECK 支票 / OTHER 其他
    method: Mapped[str] = mapped_column(
        String(20), default="TRANSFER", comment="CASH/TRANSFER/CHECK/OTHER"
    )
    # 到账时间与 created_at 分开：可能是昨天到账、今天补录
    received_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="到账时间"
    )
    operator_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="经办人"
    )
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")

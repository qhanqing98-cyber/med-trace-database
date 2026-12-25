"""到货与验收入库（arrival / inbound / inbound_item）的 ORM 映射，对照 db/05_inbound.sql。

为什么"到货"和"入库"要拆成两张单，而不是一步到位？
真实仓库里这是两个岗位、两个时点的动作：
- 到货（arrival）：货到门口，仓管登记"某采购单来了多少"，此时货还不能卖；
- 入库（inbound）：质检给出结论后，按批次、按库位真正记账（写 inventory + stock_ledger）。
拆开的好处：
1. 到货与验收可以有时间差，质检不合格的行走 qc_result=FAIL 进隔离库存，不用先入后调；
2. 一次到货可以产生多张入库单（部分合格、分次入库），反过来也成立；
3. 每张单据各自有号、有状态、有操作人，出问题能追到"谁在哪一步做的"。

这两张表的 DDL 里都**没有 created_at / updated_at**（时间靠单据上的业务时间
arrived_at / confirmed_at 和既有字段表达），所以 ORM 不能套 CreatedAtMixin，
否则查询会去找不存在的列。
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class Arrival(Base):
    """到货登记。一张到货单只针对一张采购单（po_id）。"""

    __tablename__ = "arrival"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    arrival_no: Mapped[str] = mapped_column(String(32), unique=True, comment="到货单号")
    po_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("purchase_order.id"), comment="关联采购单"
    )
    # arrived_at 没有数据库默认值：必须由业务传入（补录历史单据时要能填过去的日期）。
    arrived_at: Mapped[datetime] = mapped_column(DateTime, comment="到货时间")
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING", comment="PENDING/INSPECTED/CANCELLED"
    )
    created_by: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="登记人"
    )
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")


class Inbound(Base):
    """验收入库单头。确认（CONFIRMED）时才真正改库存，草稿阶段不动账。"""

    __tablename__ = "inbound"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    inbound_no: Mapped[str] = mapped_column(String(32), unique=True, comment="入库单号")
    arrival_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("arrival.id"), comment="关联到货单"
    )
    # 入库仓库在单头、具体库位在明细行：一次入库可以分散到同一仓库的多个库位。
    warehouse_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("warehouse.id"), comment="入库仓库"
    )
    status: Mapped[str] = mapped_column(
        String(20), default="DRAFT", comment="DRAFT/CONFIRMED/CANCELLED"
    )
    created_by: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="制单人"
    )
    # 确认人 / 确认时间在确认那一刻写入；草稿阶段为 NULL。
    # 这两个字段是"改不动历史"的抓手：谁确认的、什么时候确认的，事后不可篡改。
    confirmed_by: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="确认人"
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, comment="确认时间")
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")

    items: Mapped[list["InboundItem"]] = relationship(back_populates="inbound")


class InboundItem(Base):
    """验收入库明细行：一条 = 一个批次 × 一个库位 × 一个数量。

    三个外键各司其职：
    - po_item_id：这张入库行在核销哪条采购明细（据此推进 arrived_qty、校验超收）；
    - batch_id：货进哪个批次（批号、有效期、成本都在批次上）；
    - location_id：货放在哪个库位（库存按"批次 × 库位"记账）。
    """

    __tablename__ = "inbound_item"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    inbound_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("inbound.id"), comment="所属入库单"
    )
    po_item_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("purchase_order_item.id"), comment="关联采购明细"
    )
    batch_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("batch.id"), comment="入哪一批"
    )
    location_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("location.id"), comment="入哪个库位"
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), comment="入库数量（基本单位）")
    # 成本同样快照一份：同一批货的采购行以后可能被调整（重新议价），
    # 入库当刻的成本才是这批货的真实成本。
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), comment="基本单位成本")
    # PASS 入可售池 / FAIL 直接进冻结（隔离）—— 之后要复检放行或处置。
    qc_result: Mapped[str] = mapped_column(
        String(10), default="PASS", comment="PASS 合格入可售 / FAIL 隔离"
    )
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")

    inbound: Mapped["Inbound"] = relationship(back_populates="items")

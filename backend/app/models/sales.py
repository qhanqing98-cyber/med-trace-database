"""销售订单与出库（sales_order / sales_order_item / delivery / delivery_item）
的 ORM 映射，对照 db/07_sales.sql。

四张表的结构逻辑与采购侧刻意对称，读过采购就能对上号：

    销售订单头 ──< 销售明细（批次级）
        │                  ↑
        └──< 出库单头 ──< 出库明细（拣货批次 × 库位）

两个"不对称"的地方，正是销售的难点，必须在模型层就看清楚：

1. **销售明细直接绑定 batch_id**，而不是只写药品。
   这是"批次追溯"落到销售端的要求：出了问题要知道"卖出去的是哪一批"。
   代价是下单时就锁定了批次，所以候选批次接口必须先按 FEFO 给出可选批次，
   而库存真正扣减发生在出库确认那一刻——中间这段时间靠 shipped_qty 表达
   "已承诺但未发货"，候选接口必须扣掉这部分，否则两个销售员会把同一批货卖两次。

2. **出库明细与销售明细是多对一**：一条销售明细可能拆成多次、多个库位发货
   （库里同一批货分散在 A-01、A-02）。所以 shipped_qty 是累计量，
   由出库确认时用条件更新 `shipped_qty + 本次 <= qty` 推进。

时间列不对称（与 DDL 一致，套错 mixin 会查不存在的列）：
- sales_order：created_at + updated_at → TimestampMixin
- sales_order_item / delivery / delivery_item：两者都没有 → 不套 mixin
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class SalesOrder(Base, TimestampMixin):
    """销售订单头。total_amount = 明细 amount 之和，由服务层汇总，前端不传。"""

    __tablename__ = "sales_order"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    # 单号由服务端生成（SO + 日期 + 当日流水），唯一键兜底防重；
    # 与采购单同一套取号机制，见 core/numbering.py。
    order_no: Mapped[str] = mapped_column(String(32), unique=True, comment="销售单号")
    customer_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("customer.id"), comment="客户"
    )
    # 状态链：NEW 新建 → ALLOCATED 已分配 → PARTIAL 部分发货 → SHIPPED 全部发货 → CLOSED 关闭
    # NEW / ALLOCATED 可取消。迁移合法性统一在 services/state.py 里校验。
    status: Mapped[str] = mapped_column(
        String(20),
        default="NEW",
        comment="NEW/ALLOCATED/PARTIAL/SHIPPED/CLOSED/CANCELLED",
    )
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=Decimal("0.00"), comment="总金额（明细合计）"
    )
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")
    created_by: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="制单人"
    )

    # 一对多：单头 → 明细。默认懒加载，列表接口不要访问 order.items（N+1）；
    # 详情/出库接口用 selectinload 一次性预取。
    items: Mapped[list["SalesOrderItem"]] = relationship(back_populates="order")


class SalesOrderItem(Base):
    """销售订单明细（批次级）：一行 = 一个药品 + 一个指定批次。

    累计量两个，含义不同，别混：
    - shipped_qty：已发货量，出库确认时推进，是"这单还欠客户多少货"的依据；
    - returned_qty：已退货量，P5 退货裁决时推进，必须恒 ≤ shipped_qty
      （DDL 的 ck_soi_returned 兜底：没发过的货谈不上退）。
    """

    __tablename__ = "sales_order_item"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    # ON DELETE CASCADE 与 DDL 一致：删单头时明细一起走，不会留孤儿行
    so_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("sales_order.id", ondelete="CASCADE"),
        comment="所属销售单",
    )
    drug_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("drug.id"), comment="药品"
    )
    # 下单即指定批次——这是追溯最小单元，出库时按它扣库存
    batch_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("batch.id"), comment="指定批次"
    )
    # 发货库位：下单时可能还没定（同一批货分散在多库位），出库时才有值
    location_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("location.id"), comment="发货库位"
    )

    # ---------- 下单时刻的快照（药品改名/改规格不影响历史单据） ----------
    drug_name: Mapped[str] = mapped_column(String(128), comment="药品名快照")
    drug_spec: Mapped[str] = mapped_column(String(64), comment="规格快照")
    base_unit: Mapped[str] = mapped_column(String(16), comment="基本单位快照")

    # ---------- 数量与金额（一律基本单位口径） ----------
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), comment="销售数量（基本单位）")
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), comment="销售单价（快照）")
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), comment="金额 = qty * unit_price")

    # 累计发货量：出库确认时条件更新 `shipped_qty + n <= qty`，影响行数 0 即超发。
    # 与采购侧的 arrived_qty 是同一套思想：校验与写入是一条语句，没有先读后写的窗口。
    shipped_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("0.000"), comment="累计发货量"
    )
    # 累计退货量：P5 退货裁决时推进，恒 ≤ shipped_qty
    returned_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("0.000"), comment="累计退货量"
    )

    order: Mapped["SalesOrder"] = relationship(back_populates="items")


class Delivery(Base):
    """出库单头。确认（CONFIRMED）时才真正扣库存、写流水、生成应收。

    为什么出库要单独一张单，而不是在销售单上直接点"发货"？
    同一张销售单可能分批发货（先发有货的、后来补），每次发货都有独立的
    出库单号、操作人和发货时间。出问题能追到"哪一次、谁发的"。
    """

    __tablename__ = "delivery"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    delivery_no: Mapped[str] = mapped_column(String(32), unique=True, comment="出库单号")
    so_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sales_order.id"), comment="所属销售单"
    )
    status: Mapped[str] = mapped_column(
        String(20), default="DRAFT", comment="DRAFT/CONFIRMED/CANCELLED"
    )
    # 仓库操作人与制单人分开：销售单由销售员建，出库由仓管操作
    operator_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="仓库操作人"
    )
    # 发货时间：确认时写入（可回填历史），草稿阶段为 NULL
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime, comment="发货时间")
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")

    # 注意：delivery 表**没有** created_at / updated_at，所以不套 TimestampMixin
    items: Mapped[list["DeliveryItem"]] = relationship(back_populates="delivery")


class DeliveryItem(Base):
    """出库明细：一行 = 一条销售明细 × 一个实际拣货批次 × 一个实际拣货库位。

    为什么 batch_id / location_id 在这里又写一遍（销售明细里也有）？
    销售明细的批次是"承诺卖哪批"，出库明细是"实际从哪个库位拣的"。
    同一批次可能分散在多个库位，实际拣货要精确到库位才能扣对库存行。
    """

    __tablename__ = "delivery_item"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    delivery_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("delivery.id", ondelete="CASCADE"),
        comment="所属出库单",
    )
    # 对应销售明细：据它推进 shipped_qty、校验超发
    so_item_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("sales_order_item.id"),
        comment="对应销售明细",
    )
    batch_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("batch.id"), comment="实际拣货批次"
    )
    location_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("location.id"), comment="实际拣货库位"
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), comment="出库数量（基本单位）")
    # 成本快照：取自批次 unit_cost，用于出库成本与毛利核算。
    # 为什么不留到报表时再查批次？批次成本原则上不变，但"当时出库的成本"
    # 是历史事实，快照一份最稳，也避免报表 JOIN 批次表。
    unit_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal("0.0000"), comment="出库成本快照"
    )

    delivery: Mapped["Delivery"] = relationship(back_populates="items")

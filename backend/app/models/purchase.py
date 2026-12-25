"""采购订单（purchase_order / purchase_order_item）的 ORM 映射，对照 db/04_purchase.sql。

为什么拆成"单头 + 明细"两张表？
一张采购单可以买多种药、每种药还可能分批到货（同一药品不同批号）。
把每行做成独立记录，才能写"这一行已到 150/350"这种累计量，
分次到货的校验（累计到货 ≤ 采购量）才有落点。

明细行为什么要冗余存 drug_name / drug_spec / base_unit / factor / unit_cost？
单据是**历史凭证**：药品后来改名、改规格、改包装换算，都不能让三年前的采购单
跟着变。所以下单当刻把这些口径抄一份存进单据行（快照），
`StockLedger` 的成本、报表的金额也全部以这份快照为准。
"""

from decimal import Decimal

from sqlalchemy import ForeignKey, Numeric, String
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class PurchaseOrder(Base, TimestampMixin):
    """采购订单头。金额 = 明细 amount 之和，由服务层汇总后写入，前端不传。"""

    __tablename__ = "purchase_order"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    # 单号由服务端生成（前缀 PO + 日期 + 序列），唯一键兜底防重。
    # 靠数据库唯一键而不是"先查再插"保证：并发下查重必然有窗口。
    order_no: Mapped[str] = mapped_column(String(32), unique=True, comment="采购单号")
    supplier_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("supplier.id"), comment="供应商"
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default="DRAFT",
        comment="DRAFT/SUBMITTED/PARTIAL/RECEIVED/CLOSED/CANCELLED",
    )
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=Decimal("0.00"), comment="总金额（明细合计）"
    )
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")
    created_by: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="制单人"
    )

    # 一对多：单头 → 明细。默认懒加载，"用到才查"，所以列表接口里不要访问
    # order.items（20 条订单会变成 21 次查询）；详情接口要 selectinload 预取。
    items: Mapped[list["PurchaseOrderItem"]] = relationship(back_populates="order")


class PurchaseOrderItem(Base):
    """采购订单明细行。被 inbound_item.po_item_id 引用——到货要落到具体是哪一行。"""

    __tablename__ = "purchase_order_item"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    po_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("purchase_order.id"), comment="所属采购单"
    )
    drug_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("drug.id"), comment="药品"
    )

    # ---------- 下单时刻的快照（药品后来改了也不影响这张单） ----------
    drug_name: Mapped[str] = mapped_column(String(128), comment="药品名快照")
    drug_spec: Mapped[str] = mapped_column(String(64), comment="规格快照")
    base_unit: Mapped[str] = mapped_column(String(16), comment="基本单位快照")
    # 录入单位：可能按"箱"下单，也可能直接按"盒"。为空表示就用基本单位。
    pack_unit: Mapped[str | None] = mapped_column(String(16), comment="录入用包装单位")
    # 1 包装单位 = factor 个基本单位。库存只记基本单位，这个系数负责换算。
    factor: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("1.000"), comment="1 包装 = factor 基本单位"
    )

    # ---------- 数量与金额 ----------
    # qty 一律是**基本单位**数量：换算在入库前完成，库里永远只有一套数量口径。
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), comment="采购数量（基本单位）")
    # unit_price 是包装单位单价（用户报价的习惯口径）；
    # unit_cost 是折算到基本单位的成本（建批次、记流水用）；
    # amount = qty * unit_cost，保留 2 位。
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), comment="包装单位单价（快照）")
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), comment="基本单位成本 = 单价/系数")
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), comment="金额 = qty * unit_cost")

    # 累计到货量：每次到货用条件更新 `SET arrived_qty = arrived_qty + n
    # WHERE arrived_qty + n <= qty` 推进，影响行数为 0 即"超收"。
    # 这样校验与写入是同一条语句，不存在"先读后写"的并发窗口。
    arrived_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("0.000"), comment="累计到货量"
    )
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")

    order: Mapped["PurchaseOrder"] = relationship(back_populates="items")

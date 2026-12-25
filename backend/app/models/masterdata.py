"""主数据（P2）的 ORM 映射：供应商、客户、药品、包装、仓库、库位。

对照 db/02_masterdata.sql。这六张表是全系统的"字典"，
被采购、入库、销售、退货等所有单据引用，所以风险最高的是**改错、删错**，
而不是查询性能——后面 service 层会专门处理"被引用就不能删"。

两组一对多关系：
- 药品 1—N 包装：一盒/一箱等于多少个基本单位（库存只按基本单位记账）
- 仓库 1—N 库位：库存按"批次 × 库位"存放
"""

from decimal import Decimal

from sqlalchemy import ForeignKey, Numeric, String
from sqlalchemy.dialects.mysql import BIGINT, TINYINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, TimestampMixin


class Supplier(Base, CreatedAtMixin):
    """供应商。被 purchase_order.supplier_id 与 batch.supplier_id 引用。"""

    __tablename__ = "supplier"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, comment="供应商编码")
    name: Mapped[str] = mapped_column(String(128), comment="供应商名称")
    # 可空列写成 `str | None`：SQLAlchemy 2.x 会据此自动推断 nullable=True，
    # 不需要再手写 nullable=True，也不会出现"类型说必填、库说可空"的矛盾
    contact: Mapped[str | None] = mapped_column(String(50), comment="联系人")
    phone: Mapped[str | None] = mapped_column(String(32), comment="联系电话")
    address: Mapped[str | None] = mapped_column(String(255), comment="地址")
    status: Mapped[int] = mapped_column(TINYINT, default=1, comment="1 合作中 0 停用")

    @property
    def is_active(self) -> bool:
        return self.status == 1


class Customer(Base, CreatedAtMixin):
    """机构客户（医院、连锁药房）。被 sales_order.customer_id 引用。"""

    __tablename__ = "customer"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, comment="客户编码")
    name: Mapped[str] = mapped_column(String(128), comment="客户名称")
    contact: Mapped[str | None] = mapped_column(String(50), comment="联系人")
    phone: Mapped[str | None] = mapped_column(String(32), comment="联系电话")
    address: Mapped[str | None] = mapped_column(String(255), comment="地址")
    # CASH 现结 / CREDIT 账期：决定出库后是否生成应收（P4 会用到）
    settle_type: Mapped[str] = mapped_column(String(20), default="CREDIT", comment="CASH/CREDIT")
    status: Mapped[int] = mapped_column(TINYINT, default=1, comment="1 合作中 0 停用")

    @property
    def is_active(self) -> bool:
        return self.status == 1


class Drug(Base, TimestampMixin):
    """药品品种。

    关键概念：**库存的唯一计量单位是 base_unit**（盒/瓶），
    箱只是采购时的便利单位，换算关系存在 drug_pack 里。
    这样库存、流水、对账永远只有一套数量口径，"200 箱还是 40000 盒"的歧义不存在。
    """

    __tablename__ = "drug"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, comment="药品编码")
    generic_name: Mapped[str] = mapped_column(String(128), comment="通用名")
    trade_name: Mapped[str | None] = mapped_column(String(128), comment="商品名")
    spec: Mapped[str] = mapped_column(String(64), comment="规格，如 0.25g*24粒/盒")
    dosage_form: Mapped[str] = mapped_column(String(32), comment="剂型")
    manufacturer: Mapped[str] = mapped_column(String(128), comment="生产企业")
    base_unit: Mapped[str] = mapped_column(String(16), comment="基本单位（库存计量）")
    storage_condition: Mapped[str] = mapped_column(String(64), default="常温", comment="储存条件")
    is_prescription: Mapped[int] = mapped_column(TINYINT, default=0, comment="1 处方药")
    status: Mapped[int] = mapped_column(TINYINT, default=1, comment="1 在营 0 停用")

    # 一对多：药品 → 包装。默认 lazy="select"，即"用到才查"。
    # 注意：列表接口里绝不能访问 drug.packs，否则 100 条药品会变成 101 次查询（N+1）；
    # 详情接口要显式 `selectinload(Drug.packs)` 一次性预取。
    packs: Mapped[list["DrugPack"]] = relationship(back_populates="drug")

    @property
    def is_active(self) -> bool:
        return self.status == 1


class DrugPack(Base):
    """包装单位与换算：1 个 pack_unit = factor 个 base_unit。

    factor 用 Decimal(14,3) 而不是 float：0.1 + 0.2 != 0.3 的浮点误差
    会直接体现为"对账差 0.001 盒"，这类差异在课程设计里最致命。
    """

    __tablename__ = "drug_pack"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    drug_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("drug.id"), comment="所属药品"
    )
    pack_unit: Mapped[str] = mapped_column(String(16), comment="包装单位，如 盒/箱")
    factor: Mapped[Decimal] = mapped_column(Numeric(14, 3), comment="1 包装 = factor 基本单位")
    is_purchase_default: Mapped[int] = mapped_column(TINYINT, default=0, comment="采购默认单位")

    drug: Mapped["Drug"] = relationship(back_populates="packs")


class Warehouse(Base):
    """仓库。wtype 区分主仓 / 退货仓 / 隔离仓——退货与召回要进专门的仓。"""

    __tablename__ = "warehouse"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, comment="仓库编码")
    name: Mapped[str] = mapped_column(String(64), comment="仓库名称")
    wtype: Mapped[str] = mapped_column(String(20), default="MAIN", comment="MAIN/RETURN/QUARANTINE")
    status: Mapped[int] = mapped_column(TINYINT, default=1, comment="1 启用 0 停用")

    locations: Mapped[list["Location"]] = relationship(back_populates="warehouse")


class Location(Base):
    """库位。库存记录到"批次 × 库位"，所以库位是库存的最小坐标。"""

    __tablename__ = "location"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    warehouse_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("warehouse.id"), comment="所属仓库"
    )
    code: Mapped[str] = mapped_column(String(32), comment="库位码")
    name: Mapped[str] = mapped_column(String(64), comment="库位名称")
    status: Mapped[int] = mapped_column(TINYINT, default=1, comment="1 启用 0 停用")

    warehouse: Mapped["Warehouse"] = relationship(back_populates="locations")

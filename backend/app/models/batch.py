"""批次（batch）的 ORM 映射，对照 db/03_batch.sql。

为什么批次要独立成表，而不是在库存行上记一个"批号"字符串？
1. 追溯：召回是按批次的（"批号 AMX20250615 全部冻结"），必须有稳定的 batch_id，
   让库存、出入库流水、销售明细都能指回来，串成一条链。
2. 成本：同一药品不同批次进价不同（unit_cost），出库时才算得出成本与毛利。
3. 有效期：批次是唯一带 expiry_date 的实体，FEFO（先到期先出）靠它排序。

唯一键 (drug_id, batch_no)：批号只在同一药品内唯一，不同药品可能撞名。
本表**没有 updated_at**，只有 created_at —— 批次建立后除 status 外基本不改。
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin


class Batch(Base, CreatedAtMixin):
    """药品批次。被 inventory / stock_ledger / inbound_item 引用。"""

    __tablename__ = "batch"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    drug_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("drug.id"), comment="所属药品"
    )
    batch_no: Mapped[str] = mapped_column(String(64), comment="生产批号")
    production_date: Mapped[date] = mapped_column(Date, comment="生产日期")
    # "有效期至（含当日可售）"是业务口径：expiry_date 当天仍能卖，次日起失效。
    # 所以判断过期必须用 `expiry_date < today` 而不是 `<= today`。
    expiry_date: Mapped[date] = mapped_column(Date, comment="有效期至（含当日可售）")
    supplier_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("supplier.id"), comment="来源供应商"
    )
    # 基本单位成本：采购行把"包装单价 / 换算系数"折算后落到批次上，
    # 之后出库、退货、召回处置都用这一份成本，不回头再查采购单。
    unit_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal("0.0000"), comment="基本单位成本"
    )
    # 状态是字符串而不是枚举数字：打印日志、直接看库时一眼能读懂；
    # 取值由 DDL 的 CHECK 约束兜底，ORM 只做映射不重复校验。
    status: Mapped[str] = mapped_column(
        String(20),
        default="NORMAL",
        comment="NORMAL/QUARANTINE/EXPIRED/RECALLED/DISPOSED",
    )
    # 首次入库时间与 created_at 不同：批次可能在入库单草稿阶段就先建好，
    # 真正入库确认时才写 first_inbound_at，报表的库龄/周转要按它算。
    first_inbound_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="首次入库时间"
    )

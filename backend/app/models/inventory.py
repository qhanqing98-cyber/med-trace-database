"""库存与库存流水（inventory / stock_ledger）的 ORM 映射，对照 db/06_inventory.sql。

这两张表的关系是这个系统最核心的一条规则：
**inventory 是余额，stock_ledger 是流水，任何变动必须同时写两边。**

- inventory 按 (batch_id, location_id) 唯一，一条记录 = 某批货在某库位的账；
  三列数量满足 `qty_on_hand = qty_available + qty_frozen`（DDL 里有 CHECK 兜底）。
- stock_ledger 是只追加的流水：每进出一笔写一行，带 balance_after，
  随时能"从零累加流水"复算出余额，和 inventory 对上就是账平。

只改余额不写流水，或只写流水不改余额，都会让"查得到、算得平"这条验收标准失效，
所以后面的服务层里这两件事永远在同一个事务里成对出现。

另外注意两张表的时间列不对称：
- inventory 只有 updated_at（余额是被覆盖写的，没有"创建时间"的意义）；
- stock_ledger 只有 created_at（流水一旦写入就不再改）。
因此都不能套 CreatedAtMixin/TimestampMixin，按 DDL 实际列手写。
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.dialects.mysql import BIGINT, INTEGER, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin


class Inventory(Base):
    """批次库位库存余额。库存查询、FEFO 候选、扣减都以它为准。"""

    __tablename__ = "inventory"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("batch.id"), comment="批次"
    )
    location_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("location.id"), comment="库位"
    )
    # 账面量：这批货在这个库位一共有多少（含可售 + 冻结）
    qty_on_hand: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("0.000"), comment="账面数量"
    )
    # 可售量：只有它允许被销售出库占用；过期/待检/召回的数量会被挪到冻结
    qty_available: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("0.000"), comment="可售数量"
    )
    # 冻结量：待检、隔离、召回、过期占用的部分，账上有货但不能卖
    qty_frozen: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("0.000"), comment="冻结数量"
    )
    # 乐观锁版本号：DDL 里保留了这一列，但 P4 的出库扣减用的是
    # `SELECT ... FOR UPDATE` 行锁（升序加锁防死锁），比版本号重试更直观。
    # 这里只做映射，不参与逻辑，避免"模型说一套、代码做一套"。
    version: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), default=0, comment="乐观锁版本"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="更新时间"
    )


class StockLedger(Base, CreatedAtMixin):
    """库存流水（只追加）。每次库存变动写一行，是人工对账的原始凭证。"""

    __tablename__ = "stock_ledger"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    ledger_no: Mapped[str] = mapped_column(String(40), unique=True, comment="流水号")
    # 业务类型限定在 10 种之内（DDL 的 CHECK 约束）：采购入库、销售出库、
    # 销售退货入库、退货放行/隔离、召回冻结/退回/处置、盘点调整、过期核销。
    # 报表按 biz_type 分类汇总收发存，所以它是"流水分类主键"。
    biz_type: Mapped[str] = mapped_column(String(24), comment="业务类型")
    # 来源单据号 + 来源明细行：从流水可以一键回到是哪张单、哪一行造成的变动。
    biz_no: Mapped[str] = mapped_column(String(32), comment="来源单据号")
    biz_item_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), comment="来源单据明细行"
    )
    batch_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("batch.id"), comment="批次"
    )
    location_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("location.id"), comment="库位"
    )
    # 1 入库 / -1 出库 / 0 内部转移。用方向而不是正负数量，
    # 是为了让 change_qty 恒为正数（CHECK change_qty > 0），
    # 统计时 `SUM(direction * change_qty)` 即可得到净变动。
    direction: Mapped[int] = mapped_column(TINYINT, comment="1 入库 / -1 出库 / 0 转移")
    change_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), comment="变动量（正数）")
    # 变动后的账面量：把流水按时间顺序串起来，"上一行的 balance_after + 本行变动"
    # 必须等于本行 balance_after，这就是可以自动验算的地方。
    balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 3), comment="变动后账面量")
    unit_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal("0.0000"), comment="单位成本"
    )
    operator_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("sys_user.id"), comment="操作人"
    )
    # 幂等键：形如 PIN:IN20260101:1:1（业务:单据号:行:库位）。
    # 唯一键兜底——同一个业务动作重试时第二次插入直接冲突，
    # 服务层捕获后返回首次结果，而不是把库存加两遍。
    idem_key: Mapped[str] = mapped_column(String(120), unique=True, comment="幂等键")
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")

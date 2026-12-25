"""应收与收款的数据访问。

两张表的关系是"头 + 流水"：应收头是余额（amount / received_amount / status），
收款单是只追加的凭证。所以这里的方法就两类：

- 读应收：列表、详情、按来源查（幂等判断用）；
- 读收款：某条应收下的收款汇总（对账①：应收已收 = 收款单合计）。

为什么 `get_by_source` 要按 (source_type, source_id) 查？
因为 uk_ar_source 就是这两个字段。出库确认生成应收前先查一次，
能把"重复生成"变成一句清楚的话术；并发下仍然靠唯一键 1062 兜底——
查重只是友好提示，不是并发保护。
"""

from decimal import Decimal

from sqlalchemy import func, select

from app.models.finance import Receipt, Receivable
from app.repositories.base import BaseRepository


class ReceivableRepository(BaseRepository):
    model = Receivable
    search_columns = (Receivable.receivable_no,)

    def get_by_source(self, source_type: str, source_id: int) -> Receivable | None:
        """按来源单据查应收。命中唯一键 uk_ar_source。"""
        stmt = select(Receivable).where(
            Receivable.source_type == source_type,
            Receivable.source_id == source_id,
        )
        return self.db.scalar(stmt)

    def get_for_update(self, receivable_id: int) -> Receivable | None:
        """锁应收头：收款要先读"应收 − 已收"再累加，不锁会两笔并发各收一次。"""
        stmt = (
            select(Receivable)
            .where(Receivable.id == receivable_id)
            .with_for_update()
        )
        return self.db.scalar(stmt)


class ReceiptRepository(BaseRepository):
    model = Receipt
    search_columns = (Receipt.receipt_no,)

    def list_by_receivable(self, receivable_id: int):
        """某条应收下的全部收款（对账、详情页展示用）。"""
        stmt = (
            select(Receipt)
            .where(Receipt.receivable_id == receivable_id)
            .order_by(Receipt.id)
        )
        return self.db.scalars(stmt).all()

    def sum_by_receivable(self, receivable_id: int) -> Decimal:
        """收款合计：对账①用它验证"应收已收 = 收款单合计"。"""
        stmt = select(func.coalesce(func.sum(Receipt.amount), 0)).where(
            Receipt.receivable_id == receivable_id
        )
        return Decimal(self.db.scalar(stmt) or 0)

"""应收查询与收款服务。

应收在 P4 由出库自动生成（见 services/delivery.py），本文件负责两件事：

1. **查**：应收列表/详情，支持按状态、客户、来源单号筛选；
2. **收**：登记一笔收款，并在同一事务里推进应收头的已收金额与状态。

收款的三个必答问题：

- **为什么先锁应收头？** "读余额 → 判断不超 → 累加"必须原子。
  不锁的话两笔并发收款都读到旧余额，各自通过校验，最后已收超过应收——
  DDL 的 ck_ar_received 会拦下来，但用户看到的是 4001 约束冲突，
  而我们本可以给出"还剩 X 元可收"这种清楚的话术。
- **状态怎么改？** 收满 → SETTLED；没满 → PARTIAL。
  没有"部分收但一分没收"的中间态，DDL 的 ck_ar_state 也这么规定。
- **收款单能不能改？** 不能。收款是凭证，只追加；要更正只能再开一张调整单。
  所以这里没有 update/delete 收款的方法，只有 add。
"""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.exceptions import BizError
from app.core.numbering import RECEIPT as RC_PREFIX
from app.core.numbering import next_doc_no
from app.core.response import BizCode
from app.core.timeutil import local_naive
from app.models.finance import Receipt, Receivable
from app.repositories.base import DEFAULT_PAGE_SIZE
from app.repositories.finance import ReceiptRepository, ReceivableRepository
from app.schemas.finance import ReceiptIn


class ReceivableService:
    """应收与收款。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = ReceivableRepository(db)
        self.receipt_repo = ReceiptRepository(db)

    # ------------------------------------------------------------------
    # 读
    # ------------------------------------------------------------------
    def list_page(
        self,
        *,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        keyword: str | None = None,
        status: str | None = None,
        customer_id: int | None = None,
    ):
        """应收列表：单号前缀 + 状态 + 客户。排序（新单在前）由基类统一。"""
        filters = []
        if customer_id is not None:
            filters.append(Receivable.customer_id == customer_id)
        stmt = self.repo.list_stmt(keyword=keyword, status=status, extra_filters=filters)
        return self.repo.paginate(stmt, page, page_size)

    def get_detail(self, receivable_id: int) -> Receivable:
        return self.repo.get_or_404(receivable_id, "应收单")

    def list_receipts(self, receivable_id: int):
        """某条应收下的收款记录（对账与详情页用）。"""
        self.get_detail(receivable_id)  # 先确认应收存在，避免返回空列表让人误解
        return self.receipt_repo.list_by_receivable(receivable_id)

    # ------------------------------------------------------------------
    # 收款
    # ------------------------------------------------------------------
    def receive(
        self, receivable_id: int, payload: ReceiptIn, operator_id: int
    ) -> tuple[Receipt, Receivable]:
        """登记收款并推进应收状态。

        返回 (收款单, 应收头)：前端既能展示"本次收了多少"，
        也能立刻刷新"还剩多少没收"。
        """
        with transaction(self.db):
            # 1) 锁应收头：两笔并发收款在这里排队
            receivable = self.repo.get_for_update(receivable_id)
            if receivable is None:
                raise BizError(BizCode.NOT_FOUND, f"应收单不存在：id={receivable_id}")

            if receivable.status == "CANCELLED":
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"应收单 {receivable.receivable_no} 已作废，不能收款",
                )

            balance = receivable.amount - receivable.received_amount
            if balance <= 0:
                # 已结清（或金额为 0 的应收）：再收钱就变成"多收"，必须显式拒绝
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"应收单 {receivable.receivable_no} 已结清，无需收款",
                )

            if payload.amount > balance:
                raise BizError(
                    BizCode.QTY_OVERFLOW,
                    f"收款金额 {payload.amount} 超过应收余额 {balance}，"
                    "多收部分请走预收/退款流程",
                    data={"balance": str(balance), "amount": str(payload.amount)},
                )

            receipt = Receipt(
                receipt_no=next_doc_no(self.db, RC_PREFIX),
                receivable_id=receivable.id,
                amount=payload.amount,
                method=payload.method,
                # 到账时间可回填（昨天到账、今天录），所以走统一的本地时间口径
                received_at=local_naive(payload.received_at),
                operator_id=operator_id,
                remark=payload.remark,
            )
            self.db.add(receipt)
            self.db.flush()

            # 2) 推进已收金额：与状态同一次赋值，保证 ck_ar_state 永远自洽
            receivable.received_amount += payload.amount
            receivable.status = (
                "SETTLED"
                if receivable.received_amount == receivable.amount
                else "PARTIAL"
            )

        return receipt, receivable

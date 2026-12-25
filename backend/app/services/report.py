"""报表服务：只做三件事——校验区间、取数、按药品合并/排序。

不在这里做任何金额重算或库存推导。报表的价值是"复述账本"，一旦服务层再
加一套自己的算法，报表与业务页就会各说各话。需要新口径时，加在仓储的 SQL 里。
"""

from datetime import date, datetime

from sqlalchemy.orm import Session

from app.core.exceptions import BizError
from app.core.response import BizCode
from app.repositories.report import ReportRepository, date_range
from app.schemas.report import (
    BatchInfo,
    BatchStockRow,
    BatchTraceOut,
    QualityOut,
    ReceivableStatusRow,
    StockFlowRow,
    TraceEvent,
    TraceLedgerRow,
    TurnoverRow,
)

# 追溯节点展示顺序：货先入库，才可能被卖、被退、被召回
_STAGE_ORDER = {"入库": 0, "销售": 1, "退货": 2, "召回": 3}


class ReportService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = ReportRepository(db)

    # ------------------------------------------------------------------
    # 收发存
    # ------------------------------------------------------------------
    def stock_flow(self, date_from: date, date_to: date, drug_id: int | None):
        dt_from, dt_to = date_range(date_from, date_to)
        rows = self.repo.stock_flow(dt_from, dt_to, drug_id)
        items = [StockFlowRow.model_validate(row) for row in rows]
        # 报表合计：入库/出库/调整/期末各自求和，供页脚显示
        totals = {
            "opening_qty": sum((row.opening_qty for row in items), 0),
            "in_qty": sum((row.in_qty for row in items), 0),
            "out_qty": sum((row.out_qty for row in items), 0),
            "adjust_qty": sum((row.adjust_qty for row in items), 0),
            "closing_qty": sum((row.closing_qty for row in items), 0),
        }
        return {
            "date_from": date_from,
            "date_to": date_to,
            "items": [row.model_dump() for row in items],
            "totals": {key: str(value) for key, value in totals.items()},
        }

    # ------------------------------------------------------------------
    # 购销毛利
    # ------------------------------------------------------------------
    def turnover(self, date_from: date, date_to: date):
        dt_from, dt_to = date_range(date_from, date_to)
        rows = [TurnoverRow.model_validate(row) for row in self.repo.turnover(dt_from, dt_to)]
        totals = {
            "sale_qty": sum((row.sale_qty for row in rows), 0),
            "sale_amount": sum((row.sale_amount for row in rows), 0),
            "sale_cost": sum((row.sale_cost for row in rows), 0),
            "gross_profit": sum((row.gross_profit for row in rows), 0),
            "return_qty": sum((row.return_qty for row in rows), 0),
            "return_amount": sum((row.return_amount for row in rows), 0),
            "net_amount": sum((row.net_amount for row in rows), 0),
            "purchase_qty": sum((row.purchase_qty for row in rows), 0),
            "purchase_amount": sum((row.purchase_amount for row in rows), 0),
        }
        return {
            "date_from": date_from,
            "date_to": date_to,
            "items": [row.model_dump() for row in rows],
            "totals": {key: str(value) for key, value in totals.items()},
        }

    # ------------------------------------------------------------------
    # 批次追溯
    # ------------------------------------------------------------------
    def trace(self, batch_id: int) -> BatchTraceOut:
        info = self.repo.batch_info(batch_id)
        if info is None:
            raise BizError(BizCode.NOT_FOUND, f"批次 {batch_id} 不存在")

        events: list[TraceEvent] = []
        for stage, rows in (
            ("入库", self.repo.batch_inbounds(batch_id)),
            ("销售", self.repo.batch_sales(batch_id)),
            ("退货", self.repo.batch_returns(batch_id)),
            ("召回", self.repo.batch_recalls(batch_id)),
        ):
            for row in rows:
                events.append(
                    TraceEvent(
                        stage=stage,
                        doc_no=row["doc_no"],
                        party=row["party"],
                        qty=row["qty"],
                        occurred_at=row["occurred_at"],
                        status=row["status"] or "-",
                    )
                )
        # 时间轴排序：先按"日期"，同一天内按环节先后（入库 → 销售 → 退货 → 召回），
        # 环节内再按时间。为什么不纯按时间？入库/出库的时间来自应用进程，
        # 退货/召回来自数据库默认值，两端时钟有亚秒差时会把"先卖后退"排反；
        # 而一天内的环节先后在业务上是确定的，按环节兜底既稳定又不会误导。
        events.sort(
            key=lambda e: (
                e.occurred_at is None,
                e.occurred_at.date() if e.occurred_at else datetime.min.date(),
                _STAGE_ORDER[e.stage],
                e.occurred_at or datetime.min,
            )
        )

        return BatchTraceOut(
            batch=BatchInfo.model_validate(info),
            stock=[BatchStockRow.model_validate(row) for row in self.repo.batch_stock(batch_id)],
            events=events,
            ledger=[
                TraceLedgerRow.model_validate(row) for row in self.repo.batch_ledger(batch_id)
            ],
        )

    # ------------------------------------------------------------------
    # 质量看板
    # ------------------------------------------------------------------
    def quality(self) -> QualityOut:
        expiring = self.repo.expiring()
        expired = self.repo.expired()
        frozen = self.repo.frozen()
        recalls = self.repo.active_recalls()
        pending_returns = self.repo.pending_returns()
        return QualityOut(
            expiring=expiring,
            expired=expired,
            frozen=frozen,
            recalls=recalls,
            pending_returns=pending_returns,
            summary={
                # 看板顶部四个数字：今天要看多少件事
                "expiring_cnt": len(expiring),
                "expired_cnt": len(expired),
                "frozen_cnt": len(frozen),
                "active_recall_cnt": len(recalls),
                "pending_return_cnt": len(pending_returns),
                "total_on_hand": str(self.repo.total_on_hand()),
                # 0 才健康：账面量与流水净额逐行对平，这是报表可信的前提
                "ledger_mismatch_cnt": self.repo.ledger_mismatch_count(),
            },
        )

    # ------------------------------------------------------------------
    # 应收实收
    # ------------------------------------------------------------------
    def receivables(self):
        rows = [ReceivableStatusRow.model_validate(row) for row in self.repo.receivable_status()]
        totals = {
            "ar_total": sum((row.ar_total for row in rows), 0),
            "received_total": sum((row.received_total for row in rows), 0),
            "outstanding": sum((row.outstanding for row in rows), 0),
        }
        return {
            "items": [row.model_dump() for row in rows],
            "totals": {key: str(value) for key, value in totals.items()},
        }

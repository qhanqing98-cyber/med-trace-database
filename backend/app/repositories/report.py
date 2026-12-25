"""报表的数据访问：全部是只读聚合查询。

三条口径原则决定了这里的每一条 SQL：

1. **报表只认流水与视图，不认"缓存/汇总表"**。
   收发存的期初、入库、出库、期末都从 `stock_ledger` 直接算；
   库存现状、临期、应收余额走 11_views.sql 定义的视图。
   这样"报表数字"与"业务页数字"从源头上就是同一个口径，不存在两套算法。

2. **每条流水必须且只能被归类一次**。
   收发存把 biz_type 分成三类：入库（PURCHASE_IN / SALE_RETURN_IN /
   RECALL_RETURN_IN）、出库（SALE_OUT / RECALL_DISPOSE）、其它（冻结、放行、
   隔离、过期、调整等）。三者相加 = 净变动，期末 = 期初 + 净变动。
   漏掉一类或重复归类，对账立刻不平——这是"与流水对平"的检查点。

3. **时间区间左闭右开 [from, to)**。
   期初 = 区间之前所有流水净额；期末 = 区间结束前所有流水净额。
   用半开区间，跨天统计时不会把 23:59:59 和次日 00:00:00 算重。
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.exceptions import BizError
from app.core.response import BizCode


def date_range(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    """把"日期区间"转成半开的时间区间 [from 00:00, to+1 00:00)。"""
    if date_from > date_to:
        raise BizError(BizCode.PARAM_ERROR, "开始日期不能晚于结束日期")
    return (
        datetime.combine(date_from, time.min),
        datetime.combine(date_to + timedelta(days=1), time.min),
    )


# 三类归集的定义只写一次：入库 / 出库 / 其它
_IN_BIZ = "('PURCHASE_IN','SALE_RETURN_IN','RECALL_RETURN_IN')"
_OUT_BIZ = "('SALE_OUT','RECALL_DISPOSE')"
_OTHER_BIZ = (
    "('PURCHASE_IN','SALE_RETURN_IN','RECALL_RETURN_IN','SALE_OUT','RECALL_DISPOSE')"
)

_STOCK_FLOW = text(
    f"""
    SELECT d.id AS drug_id, d.code AS drug_code, d.generic_name, d.base_unit,
           COALESCE(SUM(CASE WHEN l.created_at < :dt_from
                             THEN l.direction * l.change_qty END), 0) AS opening_qty,
           COALESCE(SUM(CASE WHEN l.created_at >= :dt_from AND l.created_at < :dt_to
                                  AND l.biz_type IN {_IN_BIZ}
                             THEN l.change_qty END), 0) AS in_qty,
           COALESCE(SUM(CASE WHEN l.created_at >= :dt_from AND l.created_at < :dt_to
                                  AND l.biz_type IN {_OUT_BIZ}
                             THEN l.change_qty END), 0) AS out_qty,
           COALESCE(SUM(CASE WHEN l.created_at >= :dt_from AND l.created_at < :dt_to
                                  AND l.biz_type NOT IN {_OTHER_BIZ}
                             THEN l.direction * l.change_qty END), 0) AS adjust_qty,
           COALESCE(SUM(CASE WHEN l.created_at < :dt_to
                             THEN l.direction * l.change_qty END), 0) AS closing_qty
    FROM stock_ledger l
    JOIN batch b ON b.id = l.batch_id
    JOIN drug d  ON d.id = b.drug_id
    WHERE l.created_at < :dt_to
      AND (:drug_id IS NULL OR d.id = :drug_id)
    GROUP BY d.id, d.code, d.generic_name, d.base_unit
    ORDER BY d.id
    """
)

_SALES_AGG = text(
    """
    SELECT d.id AS drug_id, d.code AS drug_code, d.generic_name, d.base_unit,
           SUM(di.qty) AS sale_qty,
           SUM(di.qty * soi.unit_price) AS sale_amount,
           SUM(di.qty * di.unit_cost) AS sale_cost,
           SUM(di.qty * (soi.unit_price - di.unit_cost)) AS gross_profit
    FROM delivery_item di
    JOIN delivery dl        ON dl.id = di.delivery_id AND dl.status = 'CONFIRMED'
    JOIN sales_order_item soi ON soi.id = di.so_item_id
    JOIN batch b            ON b.id = di.batch_id
    JOIN drug d             ON d.id = b.drug_id
    WHERE dl.shipped_at >= :dt_from AND dl.shipped_at < :dt_to
    GROUP BY d.id, d.code, d.generic_name, d.base_unit
    """
)

_RETURN_AGG = text(
    """
    SELECT d.id AS drug_id, SUM(r.qty) AS return_qty, SUM(r.amount) AS return_amount
    FROM sales_return r
    JOIN batch b ON b.id = r.batch_id
    JOIN drug d  ON d.id = b.drug_id
    WHERE r.created_at >= :dt_from AND r.created_at < :dt_to
      AND r.status = 'CLOSED'
    GROUP BY d.id
    """
)

_PURCHASE_AGG = text(
    """
    SELECT d.id AS drug_id, SUM(ii.qty) AS purchase_qty,
           SUM(ii.qty * ii.unit_cost) AS purchase_amount
    FROM inbound_item ii
    JOIN inbound h ON h.id = ii.inbound_id AND h.status = 'CONFIRMED'
    JOIN batch b   ON b.id = ii.batch_id
    JOIN drug d    ON d.id = b.drug_id
    WHERE h.confirmed_at >= :dt_from AND h.confirmed_at < :dt_to
    GROUP BY d.id
    """
)


class ReportRepository:
    """报表查询。所有方法只读，不提供任何写入口。"""

    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # 收发存
    # ------------------------------------------------------------------
    def stock_flow(self, dt_from: datetime, dt_to: datetime, drug_id: int | None):
        rows = self.db.execute(
            _STOCK_FLOW, {"dt_from": dt_from, "dt_to": dt_to, "drug_id": drug_id}
        ).all()
        return [dict(row._mapping) for row in rows]

    # ------------------------------------------------------------------
    # 购销与毛利（销售、退货、采购三块分别聚合后在服务层按药品合并）
    # ------------------------------------------------------------------
    def turnover(self, dt_from: datetime, dt_to: datetime) -> list[dict]:
        params = {"dt_from": dt_from, "dt_to": dt_to}
        sales = {row[0]: row for row in self.db.execute(_SALES_AGG, params).all()}
        returns = {row[0]: row for row in self.db.execute(_RETURN_AGG, params).all()}
        purchases = {row[0]: row for row in self.db.execute(_PURCHASE_AGG, params).all()}

        merged: dict[int, dict] = {}
        for drug_id in set(sales) | set(returns) | set(purchases):
            sale = sales.get(drug_id)
            if sale is not None:
                base = {
                    "drug_id": sale[0],
                    "drug_code": sale[1],
                    "generic_name": sale[2],
                    "base_unit": sale[3],
                }
            else:
                # 只发生退货/采购、没有销售的药品：从视图补药品信息
                info = self.db.execute(
                    text(
                        "SELECT id, code, generic_name, base_unit FROM drug WHERE id = :id"
                    ),
                    {"id": drug_id},
                ).one()
                base = {
                    "drug_id": info[0],
                    "drug_code": info[1],
                    "generic_name": info[2],
                    "base_unit": info[3],
                }

            sale_qty = Decimal(sale[4] or 0) if sale else Decimal("0.000")
            sale_amount = Decimal(sale[5] or 0) if sale else Decimal("0.00")
            sale_cost = Decimal(sale[6] or 0) if sale else Decimal("0.00")
            gross = Decimal(sale[7] or 0) if sale else Decimal("0.00")
            ret = returns.get(drug_id)
            pur = purchases.get(drug_id)
            return_amount = Decimal(ret[2] or 0) if ret else Decimal("0.00")
            base.update(
                {
                    "sale_qty": sale_qty,
                    "sale_amount": sale_amount,
                    "sale_cost": sale_cost,
                    "gross_profit": gross,
                    "return_qty": Decimal(ret[1] or 0) if ret else Decimal("0.000"),
                    "return_amount": return_amount,
                    # 净销售额 = 销售 − 退货（退货按原单价冲减，见 P5）
                    "net_amount": sale_amount - return_amount,
                    "purchase_qty": Decimal(pur[1] or 0) if pur else Decimal("0.000"),
                    "purchase_amount": Decimal(pur[2] or 0) if pur else Decimal("0.00"),
                }
            )
            merged[drug_id] = base
        return [merged[key] for key in sorted(merged)]

    # ------------------------------------------------------------------
    # 批次追溯
    # ------------------------------------------------------------------
    def batch_info(self, batch_id: int) -> dict | None:
        row = self.db.execute(
            text(
                """
                SELECT v.batch_id, v.batch_no, v.drug_id, v.drug_code, v.generic_name,
                       v.spec, v.base_unit, v.expiry_date, v.days_left, v.batch_status,
                       v.qty_on_hand, v.qty_available, v.qty_frozen, s.name AS supplier_name
                FROM v_batch_stock v
                LEFT JOIN batch b    ON b.id = v.batch_id
                LEFT JOIN supplier s ON s.id = b.supplier_id
                WHERE v.batch_id = :batch_id
                """
            ),
            {"batch_id": batch_id},
        ).first()
        return dict(row._mapping) if row else None

    def batch_stock(self, batch_id: int) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT l.code AS location_code, w.name AS warehouse_name,
                       i.qty_on_hand, i.qty_available, i.qty_frozen
                FROM inventory i
                JOIN location l  ON l.id = i.location_id
                JOIN warehouse w ON w.id = l.warehouse_id
                WHERE i.batch_id = :batch_id AND i.qty_on_hand > 0
                ORDER BY l.id
                """
            ),
            {"batch_id": batch_id},
        ).all()
        return [dict(row._mapping) for row in rows]

    def batch_inbounds(self, batch_id: int) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT h.inbound_no AS doc_no, s.name AS party, ii.qty,
                       h.confirmed_at AS occurred_at, h.status
                FROM inbound_item ii
                JOIN inbound h  ON h.id = ii.inbound_id
                JOIN batch b    ON b.id = ii.batch_id
                LEFT JOIN supplier s ON s.id = b.supplier_id
                WHERE ii.batch_id = :batch_id
                """
            ),
            {"batch_id": batch_id},
        ).all()
        return [dict(row._mapping) for row in rows]

    def batch_sales(self, batch_id: int) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT d.delivery_no AS doc_no, c.name AS party, di.qty,
                       d.shipped_at AS occurred_at, d.status
                FROM delivery_item di
                JOIN delivery d     ON d.id = di.delivery_id
                JOIN sales_order so ON so.id = d.so_id
                JOIN customer c     ON c.id = so.customer_id
                WHERE di.batch_id = :batch_id
                """
            ),
            {"batch_id": batch_id},
        ).all()
        return [dict(row._mapping) for row in rows]

    def batch_returns(self, batch_id: int) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT r.return_no AS doc_no, c.name AS party, r.qty,
                       r.created_at AS occurred_at, r.status
                FROM sales_return r
                JOIN customer c ON c.id = r.customer_id
                WHERE r.batch_id = :batch_id
                """
            ),
            {"batch_id": batch_id},
        ).all()
        return [dict(row._mapping) for row in rows]

    def batch_recalls(self, batch_id: int) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT recall_no AS doc_no, '召回单' AS party, NULL AS qty,
                       created_at AS occurred_at, status
                FROM recall WHERE batch_id = :batch_id
                """
            ),
            {"batch_id": batch_id},
        ).all()
        return [dict(row._mapping) for row in rows]

    def batch_ledger(self, batch_id: int) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT l.ledger_no, l.biz_type, l.biz_no, l.direction, l.change_qty,
                       l.balance_after, l.created_at, loc.code AS location_code
                FROM stock_ledger l
                JOIN location loc ON loc.id = l.location_id
                WHERE l.batch_id = :batch_id
                ORDER BY l.id
                """
            ),
            {"batch_id": batch_id},
        ).all()
        return [dict(row._mapping) for row in rows]

    # ------------------------------------------------------------------
    # 质量看板
    # ------------------------------------------------------------------
    def expiring(self) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT batch_no, generic_name, spec, days_left,
                       qty_on_hand, qty_available
                FROM v_expiring_batch ORDER BY days_left, batch_id
                """
            )
        ).all()
        return [dict(row._mapping) for row in rows]

    def expired(self) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT batch_no, generic_name, days_left, qty_on_hand
                FROM v_batch_stock
                WHERE batch_status = 'EXPIRED' AND qty_on_hand > 0
                ORDER BY days_left
                """
            )
        ).all()
        return [dict(row._mapping) for row in rows]

    def frozen(self) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT batch_no, generic_name, batch_status, qty_frozen
                FROM v_batch_stock WHERE qty_frozen > 0
                ORDER BY qty_frozen DESC
                """
            )
        ).all()
        return [dict(row._mapping) for row in rows]

    def active_recalls(self) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT r.recall_no, b.batch_no, d.generic_name, r.level, r.status,
                       r.created_at
                FROM recall r
                JOIN batch b ON b.id = r.batch_id
                JOIN drug d  ON d.id = b.drug_id
                WHERE r.status <> 'CLOSED'
                ORDER BY r.id
                """
            )
        ).all()
        return [dict(row._mapping) for row in rows]

    def pending_returns(self) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT s.return_no, b.batch_no, d.generic_name, s.qty, s.created_at
                FROM sales_return s
                JOIN batch b ON b.id = s.batch_id
                JOIN drug d  ON d.id = b.drug_id
                WHERE s.status = 'PENDING_QC'
                ORDER BY s.created_at
                """
            )
        ).all()
        return [dict(row._mapping) for row in rows]

    def ledger_mismatch_count(self) -> int:
        """对账：账面量 ≠ 流水净额的 (批次,库位) 行数。健康时必须是 0。"""
        return int(
            self.db.scalar(
                text(
                    """
                    SELECT COUNT(*) FROM (
                        SELECT v.id
                        FROM inventory v
                        LEFT JOIN stock_ledger l
                               ON l.batch_id = v.batch_id AND l.location_id = v.location_id
                        GROUP BY v.id, v.qty_on_hand
                        HAVING v.qty_on_hand <> COALESCE(SUM(l.change_qty * l.direction), 0)
                    ) t
                    """
                )
            )
            or 0
        )

    def total_on_hand(self) -> Decimal:
        return Decimal(self.db.scalar(text("SELECT COALESCE(SUM(qty_on_hand),0) FROM inventory")) or 0)

    # ------------------------------------------------------------------
    # 应收实收
    # ------------------------------------------------------------------
    def receivable_status(self) -> list[dict]:
        rows = self.db.execute(
            text(
                """
                SELECT customer_id, code, name, settle_type, ar_cnt,
                       ar_total, received_total, outstanding, unpaid_cnt
                FROM v_receivable_status
                ORDER BY outstanding DESC, customer_id
                """
            )
        ).all()
        return [dict(row._mapping) for row in rows]

"""报表出参模型。

报表都是聚合结果，不是实体行，所以这里沿用普通 BaseModel（不需要
from_attributes）；字段一律显式声明，前端拿到的键就固定，不会随 SQL 列漂移。
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel


class StockFlowRow(BaseModel):
    """收发存一行：期初 + 入库 − 出库 + 调整 = 期末。"""

    drug_id: int
    drug_code: str
    generic_name: str
    base_unit: str
    opening_qty: Decimal
    in_qty: Decimal
    out_qty: Decimal
    adjust_qty: Decimal
    closing_qty: Decimal


class TurnoverRow(BaseModel):
    """购销毛利一行：销售、退货、采购三块按药品合并。"""

    drug_id: int
    drug_code: str
    generic_name: str
    base_unit: str
    sale_qty: Decimal
    sale_amount: Decimal
    sale_cost: Decimal
    gross_profit: Decimal
    return_qty: Decimal
    return_amount: Decimal
    net_amount: Decimal
    purchase_qty: Decimal
    purchase_amount: Decimal


class BatchStockRow(BaseModel):
    location_code: str
    warehouse_name: str
    qty_on_hand: Decimal
    qty_available: Decimal
    qty_frozen: Decimal


class TraceEvent(BaseModel):
    """追溯节点：stage 取 入库/销售/退货/召回，按发生时间排序。"""

    stage: str
    doc_no: str
    party: str | None
    qty: Decimal | None
    occurred_at: datetime | None
    status: str


class TraceLedgerRow(BaseModel):
    ledger_no: str
    biz_type: str
    biz_no: str
    direction: int
    change_qty: Decimal
    balance_after: Decimal
    location_code: str
    created_at: datetime


class BatchInfo(BaseModel):
    batch_id: int
    batch_no: str
    drug_id: int
    drug_code: str
    generic_name: str
    spec: str
    base_unit: str
    expiry_date: date
    days_left: int
    batch_status: str
    qty_on_hand: Decimal
    qty_available: Decimal
    qty_frozen: Decimal
    supplier_name: str | None


class BatchTraceOut(BaseModel):
    """批次追溯：一屏回答"这批货从哪来、到哪去、现在还剩多少"。"""

    batch: BatchInfo
    stock: list[BatchStockRow]
    events: list[TraceEvent]
    ledger: list[TraceLedgerRow]


class ReceivableStatusRow(BaseModel):
    customer_id: int
    code: str
    name: str
    settle_type: str
    ar_cnt: int
    ar_total: Decimal
    received_total: Decimal
    outstanding: Decimal
    unpaid_cnt: int


class QualityOut(BaseModel):
    """质量看板：四类风险清单 + 对账健康指标。"""

    expiring: list[dict[str, Any]]
    expired: list[dict[str, Any]]
    frozen: list[dict[str, Any]]
    recalls: list[dict[str, Any]]
    pending_returns: list[dict[str, Any]]
    summary: dict[str, Any]

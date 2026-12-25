"""报表接口测试：全部只读，重点验证"与流水对平"的口径。

报表最容易出的问题不是报错，而是**数字自洽但不对账**（页面上期初+入−出
≠期末，或期末合计与库存页不一致）。所以这里不只是断言 200，而是把
"每行恒等式"和"期末合计 = 库存账面合计"直接写成断言——口径被改坏时测试先红。
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import engine
from app.core.deps import get_current_user
from app.core.response import BizCode
from app.main import app

API = "/api/v1"
FROM = {"date_from": "2026-01-01"}


def fake_user(role_code: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=1,
        username=f"u_{role_code.lower()}",
        real_name="测试用户",
        role_code=role_code,
        status=1,
        is_active=True,
    )


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def login_as(role_code: str) -> None:
    app.dependency_overrides[get_current_user] = lambda: fake_user(role_code)


def money(value) -> Decimal:
    return Decimal(str(value))


def test_reports_require_login(client):
    for path in (
        "/reports/stock-flow",
        "/reports/turnover",
        "/reports/trace/batch/1",
        "/reports/quality",
        "/reports/receivables",
    ):
        resp = client.get(f"{API}{path}")
        assert resp.status_code == 401
        assert resp.json()["code"] == BizCode.UNAUTHORIZED


def test_stock_flow_reconciles_with_ledger(client):
    """每行：期初 + 入 − 出 + 调 = 期末；合计期末 = 库存账面合计。"""
    login_as("ADMIN")
    data = client.get(f"{API}/reports/stock-flow", params=FROM).json()["data"]

    assert data["items"], "区间内应至少有一个药品"
    for row in data["items"]:
        assert money(row["opening_qty"]) + money(row["in_qty"]) - money(row["out_qty"]) \
            + money(row["adjust_qty"]) == money(row["closing_qty"]), row

    with engine.connect() as conn:
        on_hand = money(conn.execute(text("SELECT SUM(qty_on_hand) FROM inventory")).scalar())
    assert money(data["totals"]["closing_qty"]) == on_hand
    assert set(data) == {"date_from", "date_to", "items", "totals"}
    assert set(data["totals"]) == {
        "opening_qty", "in_qty", "out_qty", "adjust_qty", "closing_qty"
    }


def test_stock_flow_filter_by_drug(client):
    login_as("QA")
    data = client.get(
        f"{API}/reports/stock-flow", params={**FROM, "drug_id": 1}
    ).json()["data"]
    assert data["items"]
    assert all(row["drug_id"] == 1 for row in data["items"])


def test_stock_flow_rejects_reversed_range(client):
    login_as("ADMIN")
    resp = client.get(
        f"{API}/reports/stock-flow",
        params={"date_from": "2026-12-01", "date_to": "2026-01-01"},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_stock_flow_empty_range_is_zero(client):
    """区间里没有流水时返回空表，而不是报错或全量数据。"""
    login_as("ADMIN")
    data = client.get(
        f"{API}/reports/stock-flow",
        params={"date_from": "2020-01-01", "date_to": "2020-01-02"},
    ).json()["data"]
    assert data["items"] == []
    assert money(data["totals"]["closing_qty"]) == 0


def test_turnover_identity(client):
    login_as("ADMIN")
    data = client.get(f"{API}/reports/turnover", params=FROM).json()["data"]

    assert data["items"]
    totals = data["totals"]
    assert money(totals["net_amount"]) == money(totals["sale_amount"]) - money(totals["return_amount"])
    # 毛利 = 销售额 − 成本（逐行与合计同时成立）
    for row in data["items"]:
        assert money(row["gross_profit"]) == money(row["sale_amount"]) - money(row["sale_cost"])
    assert money(totals["gross_profit"]) == money(totals["sale_amount"]) - money(totals["sale_cost"])


def test_batch_trace_contains_full_chain(client):
    """取一个已召回批次：它必然有过入库、销售、召回，追溯里三环节都要出现。

    批次号不写死，从库中查 status=RECALLED 的批次，换演示数据也成立。
    """
    login_as("ADMIN")
    with engine.connect() as conn:
        batch_id = conn.execute(
            text("SELECT id FROM batch WHERE status = 'RECALLED' LIMIT 1")
        ).scalar()
    assert batch_id is not None

    data = client.get(f"{API}/reports/trace/batch/{batch_id}").json()["data"]

    assert data["batch"]["batch_id"] == batch_id
    assert data["batch"]["batch_status"] == "RECALLED"
    stages = [event["stage"] for event in data["events"]]
    assert "入库" in stages and "销售" in stages and "召回" in stages
    assert data["ledger"], "追溯必须带流水，否则无法自证"

    order = {"入库": 0, "销售": 1, "退货": 2, "召回": 3}
    # 排序口径：先日期、同日按环节先后、环节内按时间
    keys = [
        (
            event["occurred_at"] is None,
            (event["occurred_at"] or "")[:10],
            order[event["stage"]],
            event["occurred_at"] or "",
        )
        for event in data["events"]
    ]
    assert keys == sorted(keys)


def test_batch_trace_not_found(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/reports/trace/batch/999999")
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND
    assert "批次" in resp.json()["message"]


def test_quality_board_shape_and_health(client):
    login_as("WAREHOUSE")
    data = client.get(f"{API}/reports/quality").json()["data"]

    assert set(data) == {"expiring", "expired", "frozen", "recalls", "pending_returns", "summary"}
    summary = data["summary"]
    # 账面量必须与流水净额逐行对平，否则报表不可信
    assert summary["ledger_mismatch_cnt"] == 0
    assert summary["frozen_cnt"] == len(data["frozen"])
    assert summary["active_recall_cnt"] == len(data["recalls"])
    # 冻结清单里的每一行都必须真的冻结着（召回/过期/隔离都会产生冻结）
    assert data["frozen"] and all(
        money(row["qty_frozen"]) > 0 for row in data["frozen"]
    )


def test_receivables_reconciles(client):
    login_as("SALES")
    data = client.get(f"{API}/reports/receivables").json()["data"]

    with engine.connect() as conn:
        outstanding = money(
            conn.execute(
                text(
                    "SELECT COALESCE(SUM(amount - received_amount),0) FROM receivable "
                    "WHERE status <> 'CANCELLED'"
                )
            ).scalar()
        )
    assert money(data["totals"]["outstanding"]) == outstanding
    assert money(data["totals"]["ar_total"]) - money(data["totals"]["received_total"]) == outstanding


def test_receivables_requires_finance_view_role(client):
    """仓库看得到库存，但应收实收不给看 → 1003。"""
    login_as("WAREHOUSE")
    resp = client.get(f"{API}/reports/receivables")
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


def test_reports_do_not_write(client):
    """只读保证：连点两次报表，流水条数不变。"""
    login_as("ADMIN")
    with engine.connect() as conn:
        before = conn.execute(text("SELECT COUNT(*) FROM stock_ledger")).scalar()

    client.get(f"{API}/reports/quality")
    client.get(f"{API}/reports/stock-flow", params=FROM)

    with engine.connect() as conn:
        after = conn.execute(text("SELECT COUNT(*) FROM stock_ledger")).scalar()
    assert before == after

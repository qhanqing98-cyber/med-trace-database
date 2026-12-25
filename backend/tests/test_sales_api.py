"""销售 / 出库 / 应收接口的测试：权限、出参形状、筛选、错误码。

策略与采购侧一致：**只读**。种子数据（SO20260101 / DL20260101 / AR20260101）
就是基线，测试只做 GET；写接口只用"必然失败"的请求（鉴权、参数校验），
在落库之前就被拦住，不会污染数据。
写链路的正确性由 .tmp 的全链脚本验证（候选 → 下单 → 提交 → 发货 → 应收 → 收款）。
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.deps import get_current_user
from app.core.response import BizCode
from app.main import app

API = "/api/v1"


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


# ---------------------------------------------------------------------------
# 鉴权
# ---------------------------------------------------------------------------
def test_sales_requires_login(client):
    resp = client.get(f"{API}/sales-orders")
    assert resp.status_code == 401
    assert resp.json()["code"] == BizCode.UNAUTHORIZED


def test_engine_isolation_is_read_committed():
    """隔离级别必须是 READ COMMITTED，这是一条并发正确性的护栏。

    MySQL 默认 REPEATABLE READ 下，提交销售单的事务在拿到批次锁之前
    已经建立快照，"已分配量"会读到加锁前的旧值——实测 10 张单同时提交，
    本应只有 4 张成功，结果 10 张全部通过、同一批货被重复分配。
    这条测试锁住这个行为，避免有人把隔离级别改回默认值。
    """
    from sqlalchemy import text

    from app.core.db import engine

    with engine.connect() as conn:
        value = conn.execute(text("SELECT @@transaction_isolation")).scalar()
    assert value == "READ-COMMITTED"


def test_purchaser_cannot_create_sales_order(client):
    """采购能看销售单（了解动销），但不能替销售开单 → 1003。"""
    login_as("PURCHASER")
    assert client.get(f"{API}/sales-orders").json()["code"] == BizCode.OK
    resp = client.post(
        f"{API}/sales-orders",
        json={
            "customer_id": 1,
            "items": [{"drug_id": 1, "batch_id": 2, "qty": "1", "unit_price": "9.8"}],
        },
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


def test_warehouse_cannot_see_receivables(client):
    """仓管能看销售单，但账务信息只给 ADMIN / SALES → 1003。"""
    login_as("WAREHOUSE")
    resp = client.get(f"{API}/receivables")
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


def test_sales_cannot_deliver(client):
    """出库是仓管的动作，销售不能发货 → 1003。"""
    login_as("SALES")
    resp = client.post(
        f"{API}/deliveries",
        json={"so_id": 1, "items": [{"so_item_id": 1, "location_id": 1, "qty": "1"}]},
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


# ---------------------------------------------------------------------------
# 销售单
# ---------------------------------------------------------------------------
def test_sales_list_shape(client):
    login_as("ADMIN")
    body = client.get(f"{API}/sales-orders").json()
    data = body["data"]

    assert body["code"] == BizCode.OK
    assert set(data) == {"items", "total", "page", "page_size", "pages"}
    assert data["total"] >= 1
    # 列表不含明细（明细只在详情里查，避免 N+1）
    assert set(data["items"][0]) == {
        "id", "order_no", "customer_id", "status", "total_amount",
        "remark", "created_by", "created_at", "updated_at",
    }


def test_sales_detail_has_items(client):
    login_as("ADMIN")
    rows = client.get(f"{API}/sales-orders").json()["data"]["items"]
    detail = client.get(f"{API}/sales-orders/{rows[0]['id']}").json()["data"]

    assert "items" in detail and len(detail["items"]) >= 1
    item = detail["items"][0]
    # 快照字段必须出现在出参里：历史单据不跟随主数据变化
    for key in ("drug_name", "drug_spec", "base_unit", "unit_price", "amount",
                "shipped_qty", "returned_qty"):
        assert key in item


def test_sales_filter_by_status(client):
    login_as("ADMIN")
    data = client.get(f"{API}/sales-orders", params={"status": "SHIPPED"}).json()["data"]
    assert data["total"] >= 1
    assert all(row["status"] == "SHIPPED" for row in data["items"])


def test_sales_bad_status_rejected(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/sales-orders", params={"status": "PAID"})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_sales_detail_not_found(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/sales-orders/999999")
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND
    assert "销售单" in resp.json()["message"]


def test_sales_create_rejects_empty_items(client):
    """没有明细的销售单在入参层就被拒，不会进 service。"""
    login_as("SALES")
    resp = client.post(f"{API}/sales-orders", json={"customer_id": 1, "items": []})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_sales_create_rejects_unknown_field(client):
    login_as("SALES")
    resp = client.post(
        f"{API}/sales-orders",
        json={
            "customer_id": 1,
            # 单号必须由服务端生成：前端传了也不算数，直接拒绝
            "orderNo": "SO_FAKE",
            "items": [{"drug_id": 1, "batch_id": 2, "qty": "1", "unit_price": "9.8"}],
        },
    )
    assert resp.status_code == 422
    assert "orderNo" in resp.json()["message"]


# ---------------------------------------------------------------------------
# FEFO 候选
# ---------------------------------------------------------------------------
def test_candidates_fefo_and_expiring(client):
    """候选按效期升序，临期标记由服务端按阈值算，可售-已分配=可再次承诺。

    注意基线：批次 2（AMX20250615）在 P6 被召回冻结，批次状态是 RECALLED，
    所以候选里不能再出现它——这是"召回后处处生效"的一个直接验证点。
    """
    login_as("SALES")
    data = client.get(
        f"{API}/sales-orders/candidates", params={"drug_id": 1}
    ).json()["data"]
    assert data["total"] >= 1
    assert all(row["batch_no"] != "AMX20250615" for row in data["items"])

    item = data["items"][0]
    for key in ("batch_id", "batch_no", "drug_name", "spec", "base_unit",
                "expiry_date", "days_to_expiry", "is_expiring",
                "qty_available", "qty_allocated", "qty_sellable", "unit_cost"):
        assert key in item

    # 效期升序：前一批的到期日不能晚于后一批
    dates = [row["expiry_date"] for row in data["items"]]
    assert dates == sorted(dates)
    assert isinstance(item["is_expiring"], bool)
    assert Decimal(str(item["qty_sellable"])) == max(
        Decimal("0"),
        Decimal(str(item["qty_available"])) - Decimal(str(item["qty_allocated"])),
    )


def test_candidates_requires_drug_id(client):
    login_as("SALES")
    resp = client.get(f"{API}/sales-orders/candidates")
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_candidates_unknown_drug(client):
    login_as("SALES")
    resp = client.get(f"{API}/sales-orders/candidates", params={"drug_id": 999999})
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND


def test_candidates_role_guard(client):
    """采购看得到销售单，但选批次是销售的动作 → 1003。"""
    login_as("PURCHASER")
    resp = client.get(f"{API}/sales-orders/candidates", params={"drug_id": 1})
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


# ---------------------------------------------------------------------------
# 出库单
# ---------------------------------------------------------------------------
def test_delivery_list_shape_and_filter(client):
    login_as("WAREHOUSE")
    data = client.get(f"{API}/deliveries").json()["data"]
    assert data["total"] >= 1
    assert set(data["items"][0]) == {
        "id", "delivery_no", "so_id", "status", "operator_id", "shipped_at", "remark",
    }

    so_id = data["items"][0]["so_id"]
    filtered = client.get(f"{API}/deliveries", params={"so_id": so_id}).json()["data"]
    assert filtered["total"] >= 1
    assert all(row["so_id"] == so_id for row in filtered["items"])


def test_delivery_detail_has_items(client):
    login_as("WAREHOUSE")
    rows = client.get(f"{API}/deliveries").json()["data"]["items"]
    detail = client.get(f"{API}/deliveries/{rows[0]['id']}").json()["data"]
    assert "items" in detail and len(detail["items"]) >= 1
    item = detail["items"][0]
    for key in ("so_item_id", "batch_id", "location_id", "qty", "unit_cost"):
        assert key in item


def test_delivery_not_found(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/deliveries/999999")
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND


def test_delivery_create_rejects_empty_items(client):
    login_as("WAREHOUSE")
    resp = client.post(f"{API}/deliveries", json={"so_id": 1, "items": []})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_delivery_qty_must_be_positive(client):
    login_as("WAREHOUSE")
    resp = client.post(
        f"{API}/deliveries",
        json={"so_id": 1, "items": [{"so_item_id": 1, "location_id": 1, "qty": "0"}]},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


# ---------------------------------------------------------------------------
# 应收与收款
# ---------------------------------------------------------------------------
def test_receivable_list_shape(client):
    login_as("ADMIN")
    data = client.get(f"{API}/receivables").json()["data"]
    assert data["total"] >= 1
    assert set(data["items"][0]) == {
        "id", "receivable_no", "customer_id", "source_type", "source_id",
        "amount", "received_amount", "status", "due_date", "remark",
        "created_at", "updated_at",
    }


def test_receivable_detail_and_receipts(client):
    login_as("ADMIN")
    rows = client.get(f"{API}/receivables").json()["data"]["items"]
    receivable = next(row for row in rows if row["status"] == "PARTIAL")

    detail = client.get(f"{API}/receivables/{receivable['id']}").json()["data"]
    assert detail["receivable_no"] == receivable["receivable_no"]

    receipts = client.get(f"{API}/receivables/{receivable['id']}/receipts").json()["data"]
    assert len(receipts) >= 1
    for key in ("receipt_no", "receivable_id", "amount", "method", "received_at",
                "operator_id", "remark", "created_at"):
        assert key in receipts[0]


def test_receivable_not_found(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/receivables/999999")
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND
    assert "应收" in resp.json()["message"]


def test_receipt_rejects_zero_amount(client):
    """金额 0 在入参层就被拒，不会进 service 更不会落库。"""
    login_as("ADMIN")
    resp = client.post(f"{API}/receivables/1/receipts", json={"amount": "0"})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_receipt_rejects_bad_method(client):
    login_as("ADMIN")
    resp = client.post(
        f"{API}/receivables/1/receipts", json={"amount": "1.00", "method": "WECHAT"}
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR

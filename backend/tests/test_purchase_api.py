"""采购 / 到货 / 入库 / 库存接口的测试：权限、出参形状、筛选、错误码。

策略与主数据测试一致：
- **只读**。真实库里的种子数据就是基线，测试只做 GET；写接口只用"必然失败"的
  请求来验证鉴权与参数校验（在落库之前就被拦住），不会污染数据。
  写链路的正确性已由服务层实库脚本验证过（下单→到货→入库→记账）。
- 鉴权用 dependency_overrides 注入假用户，专测角色判断。
"""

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
def test_requires_login(client):
    """未登录访问采购单列表 → 1002（走真实鉴权，查库之前就返回）。"""
    resp = client.get(f"{API}/purchase-orders")
    assert resp.status_code == 401
    assert resp.json()["code"] == BizCode.UNAUTHORIZED


def test_sales_cannot_create_purchase_order(client):
    """销售不能下单 → 1003，提示里要带所需角色。"""
    login_as("SALES")
    resp = client.post(
        f"{API}/purchase-orders",
        json={"supplier_id": 1, "items": [{"drug_id": 1, "qty": "1", "unit_price": "1"}]},
    )
    assert resp.status_code == 403
    body = resp.json()
    assert body["code"] == BizCode.FORBIDDEN
    assert "ADMIN" in body["message"]


def test_qa_cannot_register_arrival(client):
    """质检不能登记到货（收货是仓管的活）→ 1003。"""
    login_as("QA")
    resp = client.post(f"{API}/arrivals", json={"po_id": 1})
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


def test_purchaser_cannot_confirm_inbound(client):
    """采购能看入库单，但不能确认入库 → 1003。"""
    login_as("PURCHASER")
    assert client.get(f"{API}/inbounds").json()["code"] == BizCode.OK
    resp = client.post(f"{API}/inbounds/1/confirm")
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


# ---------------------------------------------------------------------------
# 采购单
# ---------------------------------------------------------------------------
def test_purchase_list_shape(client):
    login_as("ADMIN")
    body = client.get(f"{API}/purchase-orders").json()
    data = body["data"]

    assert body["code"] == BizCode.OK
    assert set(data) == {"items", "total", "page", "page_size", "pages"}
    assert data["total"] >= 2
    # 列表不含明细（明细只在详情里查，避免 N+1）
    assert set(data["items"][0]) == {
        "id", "order_no", "supplier_id", "status", "total_amount",
        "remark", "created_by", "created_at", "updated_at",
    }


def test_purchase_detail_has_items(client):
    login_as("ADMIN")
    rows = client.get(f"{API}/purchase-orders").json()["data"]["items"]
    detail = client.get(f"{API}/purchase-orders/{rows[0]['id']}").json()["data"]

    assert "items" in detail and len(detail["items"]) >= 1
    item = detail["items"][0]
    # 快照字段必须出现在出参里：历史单据不跟随主数据变化
    for key in ("drug_name", "drug_spec", "base_unit", "factor", "unit_cost", "arrived_qty"):
        assert key in item


def test_purchase_filter_by_status_and_keyword(client):
    login_as("ADMIN")
    data = client.get(f"{API}/purchase-orders", params={"status": "RECEIVED"}).json()["data"]
    assert all(row["status"] == "RECEIVED" for row in data["items"])

    keyword = data["items"][0]["order_no"][:6]
    hit = client.get(f"{API}/purchase-orders", params={"keyword": keyword}).json()["data"]
    assert hit["total"] >= 1
    assert all(row["order_no"].startswith(keyword) for row in hit["items"])


def test_purchase_bad_status_rejected(client):
    """状态只允许有限集合，乱传在接口层就被拒（1001）。"""
    login_as("ADMIN")
    resp = client.get(f"{API}/purchase-orders", params={"status": "PAID"})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_purchase_detail_not_found(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/purchase-orders/999999")
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == BizCode.NOT_FOUND
    assert "采购单" in body["message"]


def test_purchase_create_rejects_empty_items(client):
    """没有明细的采购单在入参层就被拒，不会进 service 更不会落库。"""
    login_as("ADMIN")
    resp = client.post(f"{API}/purchase-orders", json={"supplier_id": 1, "items": []})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_purchase_create_rejects_unknown_field(client):
    login_as("ADMIN")
    resp = client.post(
        f"{API}/purchase-orders",
        json={
            "supplier_id": 1,
            "items": [{"drug_id": 1, "qty": "1", "unit_price": "1"}],
            # 单号必须由服务端生成：前端传了也不算数，直接拒绝
            "orderNo": "PO_FAKE",
        },
    )
    assert resp.status_code == 422
    assert "orderNo" in resp.json()["message"]


# ---------------------------------------------------------------------------
# 到货 / 入库
# ---------------------------------------------------------------------------
def test_arrival_list_shape_and_filter(client):
    login_as("WAREHOUSE")
    data = client.get(f"{API}/arrivals").json()["data"]
    assert set(data["items"][0]) == {
        "id", "arrival_no", "po_id", "arrived_at", "status", "created_by", "remark",
    }

    po_id = data["items"][0]["po_id"]
    filtered = client.get(f"{API}/arrivals", params={"po_id": po_id}).json()["data"]
    assert filtered["total"] >= 1
    assert all(row["po_id"] == po_id for row in filtered["items"])


def test_inbound_list_and_detail(client):
    login_as("WAREHOUSE")
    data = client.get(f"{API}/inbounds").json()["data"]
    assert data["total"] >= 1

    detail = client.get(f"{API}/inbounds/{data['items'][0]['id']}").json()["data"]
    assert "items" in detail and len(detail["items"]) >= 1
    item = detail["items"][0]
    for key in ("po_item_id", "batch_id", "location_id", "qty", "unit_cost", "qc_result"):
        assert key in item


def test_inbound_not_found(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/inbounds/999999")
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND


def test_inbound_create_rejects_empty_items(client):
    login_as("WAREHOUSE")
    resp = client.post(f"{API}/inbounds", json={"arrival_id": 1, "warehouse_id": 1, "items": []})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_inbound_item_batch_source_conflict(client):
    """批次二选一：同时给 batch_id 与批号，在入参层就报 1001。"""
    login_as("WAREHOUSE")
    resp = client.post(
        f"{API}/inbounds",
        json={
            "arrival_id": 1,
            "warehouse_id": 1,
            "items": [
                {
                    "po_item_id": 1,
                    "location_id": 1,
                    "qty": "1",
                    "batch_id": 1,
                    "batch_no": "X",
                    "production_date": "2026-01-01",
                    "expiry_date": "2027-01-01",
                }
            ],
        },
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


# ---------------------------------------------------------------------------
# 库存
# ---------------------------------------------------------------------------
def test_stock_ledger_shape(client):
    login_as("ADMIN")
    data = client.get(f"{API}/inventory/batches").json()["data"]
    assert data["total"] >= 1

    row = data["items"][0]
    for key in ("batch_id", "drug_name", "batch_no", "expiry_date", "location_code",
                "qty_on_hand", "qty_available", "qty_frozen", "days_to_expiry"):
        assert key in row
    # 距效期天数由服务端算，必须是整数（负数为已过期）
    assert isinstance(row["days_to_expiry"], int)
    # 余额守恒：账面 = 可售 + 冻结
    from decimal import Decimal

    assert Decimal(str(row["qty_on_hand"])) == Decimal(str(row["qty_available"])) + Decimal(
        str(row["qty_frozen"])
    )


def test_stock_ledger_filter_by_drug(client):
    login_as("SALES")
    data = client.get(f"{API}/inventory/batches", params={"drug_id": 1}).json()["data"]
    assert all(row["drug_id"] == 1 for row in data["items"])


def test_ledger_list_and_filter(client):
    login_as("QA")
    data = client.get(f"{API}/inventory/ledger").json()["data"]
    assert data["total"] >= 1
    assert set(data["items"][0]) == {
        "id", "ledger_no", "biz_type", "biz_no", "biz_item_id", "batch_id", "location_id",
        "direction", "change_qty", "balance_after", "unit_cost", "operator_id",
        "idem_key", "remark", "created_at",
    }

    purchase_in = client.get(
        f"{API}/inventory/ledger", params={"biz_type": "PURCHASE_IN"}
    ).json()["data"]
    assert purchase_in["total"] >= 1
    assert all(row["biz_type"] == "PURCHASE_IN" for row in purchase_in["items"])
    assert all(row["direction"] == 1 for row in purchase_in["items"])


def test_ledger_bad_biz_type_rejected(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/inventory/ledger", params={"biz_type": "NOT_A_TYPE"})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR

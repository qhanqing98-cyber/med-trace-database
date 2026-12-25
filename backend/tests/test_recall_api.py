"""召回接口测试：鉴权、出参形状、筛选、错误码。

只读原则同前几个域：种子数据里有一张已关闭的召回（冻结 → 通知 → 退回 →
销毁全部完成），GET 与"必然失败"的写请求足够覆盖路由与校验。
真正会改库存/批次状态的链路（冻结 → 通知 → 并发退回 → 处置 → 关闭、取消）
由 `.tmp` 全链脚本验证，并在跑完后恢复快照。
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import engine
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


def test_recalls_require_login(client):
    resp = client.get(f"{API}/recalls")
    assert resp.status_code == 401
    assert resp.json()["code"] == BizCode.UNAUTHORIZED


def test_recalls_list_shape(client):
    login_as("ADMIN")
    data = client.get(f"{API}/recalls").json()["data"]

    assert data["total"] >= 1
    assert set(data["items"][0]) == {
        "id", "recall_no", "batch_id", "reason", "level", "status",
        "created_by", "created_at", "updated_at", "closed_at",
    }


def test_recalls_filter_by_status_and_batch(client):
    login_as("ADMIN")
    closed = client.get(f"{API}/recalls", params={"status": "CLOSED"}).json()["data"]
    assert closed["total"] >= 1
    assert all(row["status"] == "CLOSED" for row in closed["items"])

    # 批次号不写死：从列表里取一张单据的批次反查（种子数据可整体替换）
    target_batch = closed["items"][0]["batch_id"]
    by_batch = client.get(f"{API}/recalls", params={"batch_id": target_batch}).json()["data"]
    assert by_batch["total"] >= 1
    assert all(row["batch_id"] == target_batch for row in by_batch["items"])


def test_recalls_bad_status_rejected(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/recalls", params={"status": "DONE"})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_recall_detail_has_notices(client):
    login_as("ADMIN")
    rows = client.get(f"{API}/recalls").json()["data"]["items"]
    detail = client.get(f"{API}/recalls/{rows[0]['id']}").json()["data"]

    assert "notices" in detail and len(detail["notices"]) >= 1
    notice = detail["notices"][0]
    # "通知 → 退回 → 处置"三段并陈列，缺一列前端就画不出闭环
    for key in ("customer_id", "notified_qty", "notified_at", "confirm_status",
                "returned_qty", "return_location_id", "returned_at",
                "dispose_method", "disposed_qty", "disposed_at", "dispose_operator_id"):
        assert key in notice


def test_recall_not_found(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/recalls/999999")
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND
    assert "召回单" in resp.json()["message"]


def test_sales_cannot_create_recall(client):
    """召回是质量决策，销售不能发起 → 1003。"""
    login_as("SALES")
    resp = client.post(f"{API}/recalls", json={"batch_id": 1, "reason": "测试"})
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


def test_warehouse_cannot_notify(client):
    """退回登记是仓库的活，通知客户不是 → 1003。"""
    login_as("WAREHOUSE")
    assert client.post(f"{API}/recalls/1/notify").json()["code"] == BizCode.FORBIDDEN


def test_recall_create_validation(client):
    login_as("QA")

    no_reason = client.post(f"{API}/recalls", json={"batch_id": 1})
    assert no_reason.status_code == 422
    assert no_reason.json()["code"] == BizCode.PARAM_ERROR

    bad_level = client.post(
        f"{API}/recalls", json={"batch_id": 1, "reason": "测试", "level": "LEVEL9"}
    )
    assert bad_level.status_code == 422

    extra = client.post(
        f"{API}/recalls",
        json={"batch_id": 1, "reason": "测试", "recall_no": "RCL_FAKE"},
    )
    assert extra.status_code == 422
    assert "recall_no" in extra.json()["message"]


def test_recall_create_unknown_batch(client):
    login_as("QA")
    resp = client.post(f"{API}/recalls", json={"batch_id": 999999, "reason": "测试"})
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND
    assert "批次" in resp.json()["message"]


def test_recall_create_rejects_recalled_batch(client):
    """已被召回的批次再发起召回 → 2002（在锁内先判状态，不写任何数据）。

    被召回的批次号不写死：从种子数据里查一个 status=RECALLED 的批次，
    这样换一套演示数据测试依然成立。
    """
    login_as("ADMIN")
    with engine.connect() as conn:
        batch_id = conn.execute(
            text("SELECT id FROM batch WHERE status = 'RECALLED' LIMIT 1")
        ).scalar()
    assert batch_id is not None, "演示数据里应至少有一个已召回批次"

    login_as("QA")
    resp = client.post(f"{API}/recalls", json={"batch_id": batch_id, "reason": "重复召回"})
    assert resp.json()["code"] == BizCode.STATE_NOT_ALLOWED
    assert "RECALLED" in resp.json()["message"]


def test_notify_unknown_recall(client):
    login_as("QA")
    resp = client.post(f"{API}/recalls/999999/notify")
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND


def test_return_validation(client):
    login_as("WAREHOUSE")
    zero = client.post(
        f"{API}/recalls/999999/returns", json={"customer_id": 1, "qty": "0"}
    )
    assert zero.status_code == 422
    assert zero.json()["code"] == BizCode.PARAM_ERROR


def test_return_on_closed_recall_rejected(client):
    """已关闭召回不能再登记退回 → 2002（在锁内先判状态，无副作用）。"""
    login_as("WAREHOUSE")
    resp = client.post(
        f"{API}/recalls/1/returns", json={"customer_id": 1, "qty": "1"}
    )
    assert resp.json()["code"] == BizCode.STATE_NOT_ALLOWED
    assert "CLOSED" in resp.json()["message"]


def test_dispose_on_closed_recall_rejected(client):
    login_as("QA")
    resp = client.post(
        f"{API}/recalls/1/dispose", json={"customer_id": 1, "method": "DESTROY"}
    )
    assert resp.json()["code"] == BizCode.STATE_NOT_ALLOWED


def test_dispose_validation(client):
    login_as("QA")
    resp = client.post(
        f"{API}/recalls/1/dispose", json={"customer_id": 1, "method": "BURN"}
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_close_closed_recall_is_idempotent(client):
    login_as("QA")
    resp = client.post(f"{API}/recalls/1/close")
    assert resp.json()["code"] == BizCode.DUPLICATE_SUBMIT


def test_cancel_closed_recall_rejected(client):
    login_as("QA")
    resp = client.post(f"{API}/recalls/1/cancel")
    assert resp.json()["code"] == BizCode.STATE_NOT_ALLOWED
    assert "CLOSED" in resp.json()["message"]

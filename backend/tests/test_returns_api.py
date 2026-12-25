"""退货与质检接口的测试：权限（四眼原则）、出参形状、筛选、错误码。

与采购/销售一致，测试保持**只读**：种子数据里有两张已结案的退货单
（SR20260101 合格、SR20260102 不合格），GET 与"必然失败"的写请求足够覆盖
路由、鉴权、入参校验。真正的库存与应收变动由 .tmp 全链脚本验证：
登记只进冻结 → 放行/隔离 → 冲减应收 → 并发超退拦截。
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


def test_returns_require_login(client):
    resp = client.get(f"{API}/returns")
    assert resp.status_code == 401
    assert resp.json()["code"] == BizCode.UNAUTHORIZED


def test_returns_list_shape(client):
    login_as("ADMIN")
    data = client.get(f"{API}/returns").json()["data"]

    assert data["total"] >= 2
    assert set(data["items"][0]) == {
        "id", "return_no", "so_id", "so_item_id", "customer_id", "batch_id",
        "location_id", "qty", "unit_price", "amount", "reason", "status",
        "created_by", "created_at", "qc_result", "qc_conclusion",
        "qc_operator_id", "qc_at",
    }


def test_returns_filter_by_status_and_so(client):
    login_as("ADMIN")
    closed = client.get(f"{API}/returns", params={"status": "CLOSED"}).json()["data"]
    assert closed["total"] >= 2
    assert all(row["status"] == "CLOSED" for row in closed["items"])

    # so_id 不写死：种子数据调整过单据编号，取列表里的第一个单据反查
    target_so = closed["items"][0]["so_id"]
    by_so = client.get(f"{API}/returns", params={"so_id": target_so}).json()["data"]
    assert by_so["total"] >= 1
    assert all(row["so_id"] == target_so for row in by_so["items"])


def test_returns_bad_status_rejected(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/returns", params={"status": "DONE"})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_return_detail_not_found(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/returns/999999")
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND
    assert "退货单" in resp.json()["message"]


def test_qa_cannot_register_return(client):
    """四眼原则：质检只能裁决，不能自己登记退货 → 1003。"""
    login_as("QA")
    resp = client.post(
        f"{API}/returns",
        json={"so_item_id": 1, "qty": "1", "reason": "测试"},
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


def test_sales_cannot_inspect_return(client):
    """销售只能登记退货，不能自己判合格 → 1003。"""
    login_as("SALES")
    resp = client.post(f"{API}/returns/1/inspect", json={"qc_result": "PASS"})
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


def test_return_create_validation(client):
    """数量必须 > 0、原因必填、不许传不存在字段；这些都在入参层被拒，不落库。"""
    login_as("SALES")

    zero = client.post(
        f"{API}/returns", json={"so_item_id": 1, "qty": "0", "reason": "测试"}
    )
    assert zero.status_code == 422
    assert zero.json()["code"] == BizCode.PARAM_ERROR

    no_reason = client.post(f"{API}/returns", json={"so_item_id": 1, "qty": "1"})
    assert no_reason.status_code == 422

    extra = client.post(
        f"{API}/returns",
        json={"so_item_id": 1, "qty": "1", "reason": "测试", "batch_id": 3},
    )
    assert extra.status_code == 422
    assert "batch_id" in extra.json()["message"]


def test_return_create_unknown_item(client):
    """销售明细不存在 → 2001，事务在写任何数据之前就结束。"""
    login_as("SALES")
    resp = client.post(
        f"{API}/returns",
        json={"so_item_id": 999999, "qty": "1", "reason": "测试"},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND
    assert "销售明细" in resp.json()["message"]


def test_inspect_requires_conclusion_on_fail(client):
    """判不合格必须写说明：在进入事务前就被拦（连退货单是否存在都不影响）。"""
    login_as("QA")
    resp = client.post(f"{API}/returns/999999/inspect", json={"qc_result": "FAIL"})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR
    assert "质检说明" in resp.json()["message"]


def test_inspect_bad_result_rejected(client):
    login_as("QA")
    resp = client.post(f"{API}/returns/1/inspect", json={"qc_result": "MAYBE"})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_inspect_unknown_return(client):
    login_as("QA")
    resp = client.post(
        f"{API}/returns/999999/inspect",
        json={"qc_result": "PASS", "qc_conclusion": "外观完好"},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == BizCode.NOT_FOUND


def test_inspect_closed_return_is_idempotent(client):
    """已结案的退货再裁决 → 3004（重复操作），而不是 2002（非法迁移）。

    两者都是"不能做"，但语义不同：用户只是点了两次，
    不该被提示成"状态机不允许"。这条测试锁住这个话术选择。
    """
    login_as("QA")
    resp = client.post(
        f"{API}/returns/1/inspect",
        json={"qc_result": "PASS", "qc_conclusion": "重复点击"},
    )
    assert resp.json()["code"] == BizCode.DUPLICATE_SUBMIT
    assert "已裁决" in resp.json()["message"]

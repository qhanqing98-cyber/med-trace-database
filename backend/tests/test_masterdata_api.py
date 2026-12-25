"""主数据接口的测试：权限、分页、出参字段、404。

策略说明（很重要）：
- **只读**。测试会连真实数据库（模拟数据是项目的基线数据），但只做查询，
  不新增/修改任何记录，所以可以反复运行、不会污染数据；
- **鉴权用 dependency_overrides 替换**。真实鉴权要跑 bcrypt + 查 sys_user，
  每个用例都登录一遍太慢；这里直接注入一个假用户，专测"角色能不能过"。
  唯一需要真实鉴权链路的是"未登录"用例，它走完整路径（但不碰数据库）。
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.deps import get_current_user
from app.core.response import BizCode
from app.main import app

API = "/api/v1"


def fake_user(role_code: str) -> SimpleNamespace:
    """伪造当前登录用户。只需要鉴权用得到的字段。"""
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
    # 每个用例结束后清掉覆盖，避免污染其他测试文件
    app.dependency_overrides.clear()


def login_as(role_code: str) -> None:
    app.dependency_overrides[get_current_user] = lambda: fake_user(role_code)


# ---------------------------------------------------------------------------
# 鉴权
# ---------------------------------------------------------------------------
def test_requires_login(client):
    """不带令牌 → 1002。这条走真实鉴权链路，且在查库之前就返回。"""
    resp = client.get(f"{API}/suppliers")
    assert resp.status_code == 401
    assert resp.json()["code"] == BizCode.UNAUTHORIZED


def test_sales_cannot_create_supplier(client):
    """销售只能写客户，不能写供应商 → 1003。"""
    login_as("SALES")
    resp = client.post(f"{API}/suppliers", json={"code": "SUP_X", "name": "越权测试"})
    assert resp.status_code == 403
    body = resp.json()
    assert body["code"] == BizCode.FORBIDDEN
    assert "ADMIN" in body["message"]


def test_warehouse_can_read_drugs(client):
    """仓管能读药品（入库要用），但不能新增药品。"""
    login_as("WAREHOUSE")
    assert client.get(f"{API}/drugs").json()["code"] == BizCode.OK

    resp = client.post(
        f"{API}/drugs",
        json={
            "code": "D_X",
            "generic_name": "越权测试",
            "spec": "1g",
            "dosage_form": "片剂",
            "manufacturer": "某厂",
            "base_unit": "盒",
            "packs": [{"pack_unit": "盒", "factor": 1}],
        },
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == BizCode.FORBIDDEN


# ---------------------------------------------------------------------------
# 列表与出参
# ---------------------------------------------------------------------------
def test_supplier_list_shape(client):
    """列表返回统一分页结构，且字段集合是白名单（不会多吐 ORM 内部属性）。"""
    login_as("ADMIN")
    body = client.get(f"{API}/suppliers").json()
    data = body["data"]

    assert body["code"] == BizCode.OK
    assert set(data) == {"items", "total", "page", "page_size", "pages"}
    assert data["total"] >= 3
    assert set(data["items"][0]) == {
        "id", "code", "name", "contact", "phone", "address", "status", "created_at",
    }


def test_pagination_out_of_range_rejected(client):
    """越界分页在接口层就被 ge/le 拒掉（400 级错误而不是悄悄改值）。

    仓储层的"驯服"（max/min）是给内部调用兜底的第二道防线，
    接口这一层有 Pydantic 约束在，越界直接 1001 更清楚。
    """
    login_as("ADMIN")
    for params in ({"page": 0}, {"page_size": 9999}):
        resp = client.get(f"{API}/suppliers", params=params)
        assert resp.status_code == 422
        assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_keyword_search(client):
    login_as("ADMIN")
    data = client.get(f"{API}/suppliers", params={"keyword": "SUP00"}).json()["data"]
    assert data["total"] >= 3
    assert all(row["code"].startswith("SUP00") for row in data["items"])


def test_drug_list_has_no_packs_but_detail_does(client):
    """列表出参不含 packs（避免 N+1），详情含 packs。"""
    login_as("ADMIN")
    rows = client.get(f"{API}/drugs").json()["data"]["items"]
    assert "packs" not in rows[0]

    detail = client.get(f"{API}/drugs/{rows[0]['id']}").json()["data"]
    assert "packs" in detail
    assert len(detail["packs"]) >= 1
    # Decimal 序列化成字符串，前端不会掉进浮点误差
    assert isinstance(detail["packs"][0]["factor"], str)


def test_location_filter_by_warehouse(client):
    login_as("ADMIN")
    data = client.get(f"{API}/locations", params={"warehouse_id": 2}).json()["data"]
    assert data["total"] >= 1
    assert all(row["warehouse_id"] == 2 for row in data["items"])


# ---------------------------------------------------------------------------
# 错误码
# ---------------------------------------------------------------------------
def test_detail_not_found(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/drugs/999999")
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == BizCode.NOT_FOUND
    assert "药品" in body["message"]


def test_invalid_query_param(client):
    login_as("ADMIN")
    resp = client.get(f"{API}/suppliers", params={"status": 5})
    assert resp.status_code == 422
    assert resp.json()["code"] == BizCode.PARAM_ERROR


def test_extra_field_rejected(client):
    """多传未知字段直接报 1001，而不是静默忽略。"""
    login_as("ADMIN")
    resp = client.post(f"{API}/suppliers", json={"code": "SUP_Y", "name": "X", "supplierName": "Y"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == BizCode.PARAM_ERROR
    assert "supplierName" in body["message"]

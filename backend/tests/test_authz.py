"""角色鉴权的测试。

技巧：用 `app.dependency_overrides[get_current_user]` 把"解 token + 查库"
换成直接返回一个假用户，这样能脱离数据库专测角色判断。

dependency_overrides 是 FastAPI 官方给的替换机制，键是原依赖函数对象。
它比"在代码里加 if testing" 干净得多，也说明依赖注入的真正价值：
鉴权可以被单独替换、单独测试。
"""

from types import SimpleNamespace

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.deps import get_current_user, require_roles
from app.core.exceptions import register_exception_handlers
from app.core.response import BizCode, success, trace_id_middleware


def build_client(current_user: SimpleNamespace | None = None) -> TestClient:
    app = FastAPI()
    app.middleware("http")(trace_id_middleware)
    register_exception_handlers(app)

    @app.get("/admin-only")
    def admin_only(user=Depends(require_roles("ADMIN"))):
        return success({"role": user.role_code})

    @app.get("/stock-op")
    def stock_op(user=Depends(require_roles("WAREHOUSE", "ADMIN"))):
        return success({"role": user.role_code})

    @app.get("/me")
    def me(user=Depends(get_current_user)):
        return success({"id": user.id, "role": user.role_code})

    if current_user is not None:
        app.dependency_overrides[get_current_user] = lambda: current_user
    return TestClient(app, raise_server_exceptions=False)


def fake(role: str) -> SimpleNamespace:
    return SimpleNamespace(id=9, role_code=role, username=f"u_{role}", is_active=True)


def test_role_allowed():
    client = build_client(fake("ADMIN"))
    body = client.get("/admin-only").json()
    assert body["code"] == BizCode.OK
    assert body["data"]["role"] == "ADMIN"


def test_role_forbidden():
    client = build_client(fake("SALES"))
    resp = client.get("/admin-only")
    assert resp.status_code == 403
    body = resp.json()
    assert body["code"] == BizCode.FORBIDDEN
    # 提示里要带上所需角色，方便定位是权限而不是参数问题
    assert "ADMIN" in body["message"]


def test_multi_role_allowed():
    """WAREHOUSE 与 ADMIN 都允许访问同一个接口。"""
    assert build_client(fake("WAREHOUSE")).get("/stock-op").json()["code"] == BizCode.OK
    assert build_client(fake("ADMIN")).get("/stock-op").json()["code"] == BizCode.OK
    assert build_client(fake("QA")).get("/stock-op").json()["code"] == BizCode.FORBIDDEN


def test_missing_token_returns_1002():
    """不覆盖依赖时走真实逻辑：没带 Authorization 头 → 1002，且不该连库。"""
    client = build_client(None)
    resp = client.get("/me")
    assert resp.status_code == 401
    body = resp.json()
    assert body["code"] == BizCode.UNAUTHORIZED
    assert body["message"] == "请先登录"

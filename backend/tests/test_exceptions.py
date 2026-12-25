"""统一响应体与全局异常处理的单元测试。

刻意不连数据库：用一个临时 FastAPI 实例挂上同一套处理器，
专测"请求进来 → 处理器怎么翻译 → 响应长什么样"这段逻辑。
真实数据库的约束冲突另由集成验证覆盖。
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BizError, register_exception_handlers
from app.core.response import BizCode, success, trace_id_middleware


def build_client() -> TestClient:
    """构造一个最小应用：只有中间件 + 处理器 + 几个用于触发错误的探针路由。"""
    app = FastAPI()
    app.middleware("http")(trace_id_middleware)
    register_exception_handlers(app)

    @app.get("/ok")
    def ok():
        return success({"hello": "world"})

    @app.get("/need-int")
    def need_int(qty: int):
        # qty 类型写错时由 FastAPI 抛 RequestValidationError
        return success({"qty": qty})

    @app.get("/stock")
    def stock():
        # 模拟 service 层抛业务异常
        raise BizError(BizCode.STOCK_NOT_ENOUGH, "可售数量不足：需要 10.000，可用 3.000")

    @app.get("/duplicate")
    def duplicate():
        # 模拟 MySQL 1062：PyMySQL 的 errno 在 args[0]
        raise IntegrityError(
            "INSERT INTO sys_user ...",
            {},
            Exception(1062, "Duplicate entry 'admin' for key 'uk_sys_user_username'"),
        )

    @app.get("/check-fail")
    def check_fail():
        # 模拟 MySQL 3819：CHECK 约束失败
        raise IntegrityError("UPDATE inventory ...", {}, Exception(3819, "CHECK constraint violated"))

    @app.get("/boom")
    def boom():
        raise RuntimeError("故意炸一个未捕获异常")

    return TestClient(app, raise_server_exceptions=False)


client = build_client()


def test_success_envelope():
    body = client.get("/ok").json()
    assert body["code"] == 0
    assert body["message"] == "ok"
    assert body["data"] == {"hello": "world"}
    # 没有传 X-Trace-Id 时应自动生成一个非空的 id
    assert body["trace_id"] and body["trace_id"] != "-"


def test_trace_id_propagated():
    """调用方传入 X-Trace-Id 时，响应体与响应头都应原样带回。"""
    resp = client.get("/ok", headers={"X-Trace-Id": "abc123"})
    assert resp.json()["trace_id"] == "abc123"
    assert resp.headers["X-Trace-Id"] == "abc123"


def test_validation_error_mapped_to_1001():
    resp = client.get("/need-int", params={"qty": "十箱"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == BizCode.PARAM_ERROR
    assert "qty" in body["message"]
    assert body["data"]["errors"][0]["field"] == "query.qty"


def test_biz_error_mapped_to_3001():
    resp = client.get("/stock")
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == BizCode.STOCK_NOT_ENOUGH
    assert "可售数量不足" in body["message"]


def test_duplicate_key_mapped_to_4001():
    body = client.get("/duplicate").json()
    assert body["code"] == BizCode.CONSTRAINT_CONFLICT
    # 约束名被提出来，方便定位是哪张表哪个键
    assert "uk_sys_user_username" in body["message"]


def test_check_constraint_mapped_to_4001():
    body = client.get("/check-fail").json()
    assert body["code"] == BizCode.CONSTRAINT_CONFLICT
    assert "业务约束" in body["message"]


def test_unknown_route_mapped_to_2001():
    resp = client.get("/not-exist")
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == BizCode.NOT_FOUND
    # 框架的英文默认提示被翻成中文，全站话术统一
    assert body["message"] == "接口不存在"


def test_unhandled_exception_mapped_to_5000():
    resp = client.get("/boom")
    assert resp.status_code == 500
    body = resp.json()
    assert body["code"] == BizCode.INTERNAL_ERROR
    # 不向前端泄露堆栈，只给可追查的 trace_id
    assert "RuntimeError" not in body["message"]
    assert body["trace_id"] != "-"

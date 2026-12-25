"""统一响应体：所有接口返回同一个"信封"。

为什么要统一？
1. 前端只需写一次拦截器：`code === 0` 就是成功，否则按业务码提示。
   否则每个接口的错误形态都不一样（有的是 HTTP 500、有的是 {detail: ...}），
   前端要写一堆特判。
2. 每条响应都带 trace_id，用户报"刚才下单失败"，凭这个 id 就能在后端日志里
   把这一整条请求链路捞出来，不用靠时间猜。
3. 业务码是给人看的话术依据（可售不足 / 状态不允许 / 重复提交），
   HTTP 状态码是给机器看的（网关、监控、浏览器缓存）。

信封长这样：
    {"code": 0, "message": "ok", "data": {...}, "trace_id": "3f8a1c..."}
"""

import uuid
from contextvars import ContextVar
from enum import IntEnum
from typing import Any

from fastapi import Request


class BizCode(IntEnum):
    """业务码表，与 docs/design/04-system-design.md 第 9 节一一对应。

    分段规则：1xxx 通用 / 2xxx 资源与状态 / 3xxx 库存与数量 / 4xxx 数据库 / 5xxx 未知。
    以后加码只往后追加，不改已有含义——前端是按码做判断的。
    """

    OK = 0  # 成功
    PARAM_ERROR = 1001  # 参数校验失败
    UNAUTHORIZED = 1002  # 未登录 / 令牌失效
    FORBIDDEN = 1003  # 无权限
    NOT_FOUND = 2001  # 资源不存在
    STATE_NOT_ALLOWED = 2002  # 当前状态不允许该操作
    STOCK_NOT_ENOUGH = 3001  # 可售数量不足
    QTY_OVERFLOW = 3002  # 累计数量越界（超收 / 超发 / 超退）
    BATCH_NOT_SELLABLE = 3003  # 批次不可售（过期 / 待检 / 隔离 / 召回）
    DUPLICATE_SUBMIT = 3004  # 重复提交（幂等命中）
    CONSTRAINT_CONFLICT = 4001  # 数据库约束冲突
    INTERNAL_ERROR = 5000  # 服务器内部错误


# ---------------------------------------------------------------------------
# trace_id：一次请求一个 id
# ---------------------------------------------------------------------------
# ContextVar 是"协程安全的全局变量"：并发处理时每个请求看到的是自己那份，
# 不会互相串。用普通全局变量就会把 A 请求的 id 打到 B 请求的日志上。
_trace_id: ContextVar[str] = ContextVar("trace_id", default="-")


def get_trace_id() -> str:
    """取当前请求的 trace_id；脚本/测试等无请求上下文时返回 "-"。"""
    return _trace_id.get()


def request_trace_id(request: Request) -> str:
    """从 request 上取 trace_id，取不到再退回 ContextVar。

    为什么要两条路？因为 500 场景很特殊：未捕获异常最终由 Starlette 最外层的
    ServerErrorMiddleware 处理，那时我们的中间件已经跑完 finally 把 ContextVar
    重置了，直接读 ContextVar 会拿到 "-"。所以在 request.state 上再存一份，
    保证 500 响应的信封里仍带得出可追查的 id。
    """
    return getattr(request.state, "trace_id", None) or get_trace_id()


async def trace_id_middleware(request: Request, call_next):
    """给每个请求分配 trace_id：优先用调用方传来的，便于跨服务串联。"""
    tid = request.headers.get("X-Trace-Id") or uuid.uuid4().hex[:16]
    token = _trace_id.set(tid)
    # 同步存一份到 request.state，供 500 场景下的异常处理器读取
    request.state.trace_id = tid
    try:
        response = await call_next(request)
    finally:
        # 必须 reset，否则线程池复用时会带着上一个请求的 id
        _trace_id.reset(token)
    # 回写响应头，前端/运维在浏览器 F12 里能直接看到本次请求的 id
    response.headers["X-Trace-Id"] = tid
    return response


# ---------------------------------------------------------------------------
# 组装函数
# ---------------------------------------------------------------------------
def envelope(
    code: int | BizCode,
    message: str,
    data: Any = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """信封本体。code 统一转 int，避免 JSON 里出现枚举名。

    trace_id 允许显式传入：异常处理器在"请求已结束"的时机拼响应，
    必须用它自己手里的那个 id，不能指望 ContextVar。
    """
    return {
        "code": int(code),
        "message": message,
        "data": data,
        "trace_id": trace_id or get_trace_id(),
    }


def success(data: Any = None, message: str = "ok") -> dict[str, Any]:
    """成功响应。路由里 `return success({...})` 即可。"""
    return envelope(BizCode.OK, message, data)


def page_data(items: list[Any], total: int, page: int, page_size: int) -> dict[str, Any]:
    """分页数据的标准结构（AGENT.md 要求列表接口必须分页）。

    前端拿到 total 与 page_size 就能直接喂给 Element Plus 的表格分页器，
    pages 是总页数，省得每个页面自己算。
    """
    pages = (total + page_size - 1) // page_size if page_size else 0
    return {"items": items, "total": total, "page": page, "page_size": page_size, "pages": pages}

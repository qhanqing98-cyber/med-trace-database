"""业务异常与全局异常处理。

核心思想：**只有真正意料之外的错误才允许变成 500**。
其余全部翻译成"人能看懂、前端能处理"的业务码：

    业务规则不满足   → BizError(3001, "可售数量不足：需要 10.000，可用 3.000")
    参数写错         → 1001（由 FastAPI 的校验异常自动转）
    唯一键冲突 1062  → 4001 "数据已存在：uk_sys_user_username"
    CHECK 约束 3819  → 4001 "数据不满足业务约束"
    外键被引用 1451  → 2002 "已被其他单据引用，不能删除"
    外键不存在 1452  → 2001 "关联数据不存在"

为什么非要做这层翻译？因为 MySQL 的报错是给 DBA 看的（Duplicate entry 'admin'
for key 'uk_sys_user_username'），直接甩给前端，用户看不懂，还会暴露表结构。
"""

import logging
import re
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.response import BizCode, envelope, request_trace_id

logger = logging.getLogger("medtrace.error")

# 业务码 → HTTP 状态码。业务码给前端做判断，HTTP 状态码给网关/监控识别。
# 例如"可售不足"用 409 Conflict：请求本身合法，只是与当前资源状态冲突。
_HTTP_STATUS_BY_CODE: dict[BizCode, int] = {
    BizCode.OK: 200,
    BizCode.PARAM_ERROR: 422,
    BizCode.UNAUTHORIZED: 401,
    BizCode.FORBIDDEN: 403,
    BizCode.NOT_FOUND: 404,
    BizCode.STATE_NOT_ALLOWED: 409,
    BizCode.STOCK_NOT_ENOUGH: 409,
    BizCode.QTY_OVERFLOW: 409,
    BizCode.BATCH_NOT_SELLABLE: 409,
    BizCode.DUPLICATE_SUBMIT: 409,
    BizCode.CONSTRAINT_CONFLICT: 409,
    BizCode.INTERNAL_ERROR: 500,
}


class BizError(Exception):
    """业务异常：表示"这条业务规则不允许这么做"，属于预期内的失败。

    用法（在 service 层抛，在任何一层都不用 catch）：
        raise BizError(BizCode.STOCK_NOT_ENOUGH, "可售数量不足：需要 10.000，可用 3.000")

    异常里只放"给人看的话"，不放 SQL 细节；
    data 可携带结构化信息（如当前可用量、冲突的批次号），方便前端做提示或跳转。
    """

    def __init__(
        self,
        code: int | BizCode,
        message: str,
        *,
        http_status: int | None = None,
        data: Any = None,
    ) -> None:
        self.code = BizCode(code)
        self.message = message
        # 允许个别场景覆盖默认 HTTP 状态（例如幂等命中想返回 200 而不是 409）
        self.http_status = http_status or _HTTP_STATUS_BY_CODE.get(self.code, 400)
        self.data = data
        super().__init__(message)


def _fail(
    request: Request,
    code: int | BizCode,
    message: str,
    http_status: int,
    data: Any = None,
) -> JSONResponse:
    """构造统一格式的错误响应。

    trace_id 从 request 上取而不是读 ContextVar：500 是由最外层
    ServerErrorMiddleware 处理的，那时请求中间件早已退出、ContextVar 已重置。
    """
    return JSONResponse(
        status_code=http_status,
        content=envelope(code, message, data, trace_id=request_trace_id(request)),
    )


# ---------------------------------------------------------------------------
# 1) 业务异常
# ---------------------------------------------------------------------------
async def _biz_error_handler(request: Request, exc: BizError) -> JSONResponse:
    # 用 warning 且不打印堆栈：业务失败是日常事件，不是 bug，
    # 打 traceback 只会把真正的问题淹掉。
    logger.warning(
        "[%s] %s %s -> 业务失败 %s: %s",
        request_trace_id(request),
        request.method,
        request.url.path,
        int(exc.code),
        exc.message,
    )
    return _fail(request, exc.code, exc.message, exc.http_status, exc.data)


# ---------------------------------------------------------------------------
# 2) 参数校验失败（FastAPI/Pydantic 自动抛）
# ---------------------------------------------------------------------------
async def _validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """把 pydantic 的英文校验报告整理成一句中文提示 + 明细列表。

    原始结构形如：
        [{"loc": ["body", "qty"], "msg": "Input should be a valid number", ...}]
    loc 是出错位置，"body"/"query"/"path" 表示参数来源。
    """
    details = []
    for err in exc.errors():
        # loc 里可能混有 int 下标（数组元素），统一转成字符串再拼接
        location = ".".join(str(part) for part in err.get("loc", ()))
        message_part = err.get("msg", "参数不合法")
        # pydantic 会给自定义校验器抛的 ValueError 加 "Value error, " 前缀，
        # 这层前缀对用户没有意义，去掉
        message_part = re.sub(r"^Value error,\s*", "", message_part)
        # 模型级的跨字段校验 loc 为空，用 body 兜底，避免展示成空字符串
        details.append({"field": location or "body", "message": message_part})

    if details:
        first = details[0]
        # "body 包装列表必须…"读起来别扭：整体性错误只提示原因，不带字段名
        if first["field"] == "body":
            message = f"参数校验失败：{first['message']}"
        else:
            message = f"参数校验失败：{first['field']} {first['message']}"
    else:
        message = "参数校验失败"
    return _fail(request, BizCode.PARAM_ERROR, message, 422, {"errors": details})


# ---------------------------------------------------------------------------
# 3) 数据库完整性约束（唯一键 / CHECK / 外键）
# ---------------------------------------------------------------------------
# MySQL 错误号含义（这里只处理本项目会碰到的四个）：
#   1062 违反唯一键 —— 账号重复、编码重复、幂等键重复
#   3819 违反 CHECK  —— 数量为负、qty_on_hand != 可售+冻结
#   1451 父行被子表引用 —— 删供应商前还有采购单
#   1452 子表引用了不存在的父行
_MYSQL_CONSTRAINT_MAP: dict[int, tuple[BizCode, str]] = {
    1062: (BizCode.CONSTRAINT_CONFLICT, "数据已存在，违反唯一约束"),
    3819: (BizCode.CONSTRAINT_CONFLICT, "数据不满足业务约束（如数量为负、金额不平）"),
    1451: (BizCode.STATE_NOT_ALLOWED, "该数据已被其他单据引用，不能删除"),
    1452: (BizCode.NOT_FOUND, "关联的数据不存在，外键校验失败"),
}


def _mysql_errno(exc: Exception) -> int | None:
    """从 SQLAlchemy 包装的异常里掏出 MySQL 的原始错误号。

    PyMySQL 的异常对象把 (errno, message) 放在 args 里，
    SQLAlchemy 又把它挂在 exc.orig 上，所以要剥两层。
    """
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", None)
    if args and isinstance(args[0], int):
        return args[0]
    return None


async def _integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    errno = _mysql_errno(exc)
    code, message = _MYSQL_CONSTRAINT_MAP.get(
        errno, (BizCode.CONSTRAINT_CONFLICT, "数据库约束冲突")
    )

    # 1062 的报文里带约束名，把它提出来附在提示后面，
    # 能立刻定位是哪张表的哪个唯一键（例如 uk_sys_user_username）
    if errno == 1062:
        matched = re.search(r"for key '([^']+)'", str(exc.orig))
        if matched:
            message = f"{message}：{matched.group(1)}"

    # 这类异常通常意味着前端做了非法操作，或者并发下撞了唯一键，
    # 记 warning 即可；但原始 SQL 报文要留在日志里备查。
    logger.warning("%s %s 数据库约束冲突 errno=%s: %s", request.method, request.url.path, errno, exc.orig)
    return _fail(request, code, message, _HTTP_STATUS_BY_CODE.get(code, 409))


# ---------------------------------------------------------------------------
# 4) 数据库不可用（连不上、权限错、库不存在）
# ---------------------------------------------------------------------------
async def _operational_error_handler(request: Request, exc: OperationalError) -> JSONResponse:
    """这类问题不是用户的错，也不该暴露连接串，回复统一话术并打 error 日志。"""
    errno = _mysql_errno(exc)
    logger.exception("数据库操作失败 errno=%s path=%s", errno, request.url.path)
    return _fail(
        request,
        BizCode.INTERNAL_ERROR,
        "数据库暂时不可用，请稍后重试或联系管理员",
        503,
        {"mysql_errno": errno},
    )


# ---------------------------------------------------------------------------
# 5) 框架层 HTTP 异常（404 路由不存在、405 方法不对、401 未登录…）
# ---------------------------------------------------------------------------
_HTTP_TO_BIZ: dict[int, BizCode] = {
    401: BizCode.UNAUTHORIZED,
    403: BizCode.FORBIDDEN,
    404: BizCode.NOT_FOUND,
}

# Starlette 内置的英文默认提示，翻成中文，保持全站话术一致
_FRAMEWORK_DEFAULT_DETAIL: dict[str, str] = {
    "Not Found": "接口不存在",
    "Method Not Allowed": "请求方法不被允许",
    "Not authenticated": "未登录或令牌缺失",
}


async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _HTTP_TO_BIZ.get(exc.status_code)
    if code is None:
        # 4xx 且没专门映射的（如 405），归到参数类错误；5xx 归到内部错误
        code = BizCode.INTERNAL_ERROR if exc.status_code >= 500 else BizCode.PARAM_ERROR
    detail = str(exc.detail)
    return _fail(request, code, _FRAMEWORK_DEFAULT_DETAIL.get(detail, detail), exc.status_code)


# ---------------------------------------------------------------------------
# 6) 兜底：所有没被识别的异常
# ---------------------------------------------------------------------------
async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """最后一道网。这里必须打印完整堆栈，否则线上问题无从查起。

    返回给前端的只有一句通用提示 + trace_id：堆栈属于内部信息，
    泄露出去等于把代码结构交出去。
    """
    logger.exception("未捕获异常 path=%s", request.url.path)
    return _fail(
        request,
        BizCode.INTERNAL_ERROR,
        "服务器内部错误，请把 trace_id 提供给管理员",
        500,
        {"hint": "查看后端日志中同一 trace_id 的堆栈"},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """把上面所有处理器挂到应用上，main.py 里调一次即可。

    注册顺序不影响匹配：Starlette 按异常类型精确查找，
    找不到才逐级往父类找，所以 Exception 的兜底天然排在最后。
    """
    app.add_exception_handler(BizError, _biz_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(IntegrityError, _integrity_error_handler)
    app.add_exception_handler(OperationalError, _operational_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)

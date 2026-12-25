"""认证相关的出入参。"""

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    """登录入参。

    字段约束在这里做第一道拦截：空口令、超长口令根本进不到业务层。
    max_length=64 是刻意的保守值——bcrypt 只处理 72 字节，
    而中文一个字占 3 字节，字符数限死 64 能保证绝大多数字符集不越界；
    真正的字节级校验在 core/security.py 里兜底。
    """

    username: str = Field(..., min_length=1, max_length=50, description="登录账号")
    password: str = Field(..., min_length=1, max_length=64, description="登录口令")


class UserOut(BaseModel):
    """当前用户出参。

    只列该给前端看的字段。password_hash **永远不出现在任何出参里**，
    这是最容易被忽略的泄露点：日志、返回值、异常信息都可能把它带出去。
    """

    # from_attributes=True 允许直接从 ORM 对象构造：UserOut.model_validate(user)
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    real_name: str
    role_code: str
    status: int


class LoginResult(BaseModel):
    """登录成功的返回结构。

    expires_in 是秒数，前端可以据此提前刷新或提示即将过期，
    不用自己去解析 JWT 的 exp。
    """

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut

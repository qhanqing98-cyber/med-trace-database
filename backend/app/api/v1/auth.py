"""认证接口：登录、查当前用户。

路由只做三件事：接参 → 调服务/取依赖 → 包成统一信封。
不写 SQL、不做业务判断，所以这个文件会一直很短。
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.response import success
from app.models.user import User
from app.schemas.auth import LoginRequest, LoginResult, UserOut
from app.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["认证"])
settings = get_settings()


@router.post("/login", summary="登录并获取访问令牌")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    """登录。

    入参走请求体（JSON）而不是 URL 参数：口令出现在 URL 里会被 Nginx、
    浏览器历史、代理日志记下来，等于明文泄露。
    """
    token, user = AuthService(db).login(payload.username, payload.password)
    result = LoginResult(
        access_token=token,
        expires_in=settings.jwt_expire_minutes * 60,
        user=UserOut.model_validate(user),
    )
    return success(result.model_dump())


@router.get("/me", summary="获取当前登录用户")
def me(current: User = Depends(get_current_user)) -> dict:
    """当前用户信息。

    这个接口本身没有业务价值，作用是给前端做两件事：
    1. 刷新页面后带着 localStorage 里的 token 调一次，确认 token 还有效；
    2. 拿到 role_code 决定菜单显示哪些项。
    """
    return success(UserOut.model_validate(current).model_dump())

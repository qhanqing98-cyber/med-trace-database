"""FastAPI 依赖：把"当前登录用户"变成一行 Depends 就能拿到的东西。

用法对比：
    路由里手写：读 header → 解 token → 查库 → 判状态 → 判角色（每个接口 10 行）
    依赖注入：  user: User = Depends(require_roles("ADMIN"))

依赖注入的价值不只是省代码：它让"鉴权"成为接口签名的一部分。
看签名就知道这个接口要什么角色，不用翻函数体。
"""

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.exceptions import BizError
from app.core.response import BizCode
from app.core.security import decode_token
from app.models.user import User

# auto_error=False：没带令牌时不要由 FastAPI 直接抛 403，
# 而是返回 None 交给我们抛统一格式的 1002。
# 默认的 auto_error=True 会返回 403 Not authenticated，语义也不对（应为 401）。
_bearer = HTTPBearer(auto_error=False, description="登录接口返回的 access_token")


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    """解析 Bearer 令牌 → 查出用户 → 校验状态。

    这里**每次都查库**，虽然有 token 里的 role 可用（省一次查询）。
    为什么宁可多查一次？因为用户被停用、角色被调整需要"立即生效"。
    只看 token，管理员停用某账号后对方仍能用旧 token 干 8 小时。
    角色码仍以数据库为准，token 里的 role 仅作日志/展示参考。
    """
    if credentials is None:
        raise BizError(BizCode.UNAUTHORIZED, "请先登录")

    payload = decode_token(credentials.credentials)  # 过期/伪造在这里抛 1002

    subject = payload.get("sub")
    if not subject or not str(subject).isdigit():
        # 令牌是我们自己签的，正常不会走到这里；出现了说明被改成畸形内容
        raise BizError(BizCode.UNAUTHORIZED, "登录令牌无效")

    user = db.get(User, int(subject))
    if user is None:
        # 用户被删了但 token 还没过期
        raise BizError(BizCode.UNAUTHORIZED, "登录令牌对应的用户不存在")
    if not user.is_active:
        raise BizError(BizCode.FORBIDDEN, "账号已停用，请联系管理员")

    return user


def require_roles(*roles: str):
    """角色守卫工厂：`Depends(require_roles("ADMIN", "WAREHOUSE"))`。

    写成工厂是因为不同接口要的角色不同，而依赖函数本身不能带参数。
    外层函数收角色，内层函数才是真正的依赖，FastAPI 只看内层的签名。
    """

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role_code not in roles:
            # 提示里带上需要的角色，方便联调时一眼看出是权限问题
            raise BizError(BizCode.FORBIDDEN, f"无权限，需要角色：{' / '.join(roles)}")
        return user

    return checker

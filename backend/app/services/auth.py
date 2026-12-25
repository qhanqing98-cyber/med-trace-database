"""认证服务：登录逻辑。"""

from app.core.exceptions import BizError
from app.core.response import BizCode
from app.core.security import create_access_token, verify_password
from app.models.user import User
from app.repositories.user import UserRepository
from sqlalchemy.orm import Session

# 账号不存在时也拿它跑一次 bcrypt，让"用户不存在"和"口令错误"耗时接近。
# 否则响应快慢本身就是个信号：快 = 账号不存在，攻击者据此可以批量探测有哪些账号。
_DUMMY_HASH = "$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6"


class AuthService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.users = UserRepository(db)

    def login(self, username: str, password: str) -> tuple[str, User]:
        """校验口令并签发令牌，返回 (token, user)。

        为什么"用户不存在"和"口令错误"共用一句话术？
        如果分开提示，攻击者可以先用"账号不存在"筛出有效账号，再针对性爆破。
        统一成"用户名或口令错误"，泄露的信息为零。

        这里没有 `with db.begin()`：整个流程只有一次 SELECT，没有写操作，
        不需要事务；真正的登录状态交由 JWT 承载，服务端不存会话。
        """
        user = self.users.get_by_username(username)

        if user is None:
            # 空跑一次 bcrypt，只为抹平耗时差异（结果必然为 False）
            verify_password(password, _DUMMY_HASH)
            raise BizError(BizCode.UNAUTHORIZED, "用户名或口令错误")

        if not verify_password(password, user.password_hash):
            raise BizError(BizCode.UNAUTHORIZED, "用户名或口令错误")

        # 状态检查放在口令校验之后：先证明"你是本人"，再告知"账号被停用"，
        # 否则等于向未认证者泄露账号状态
        if not user.is_active:
            raise BizError(BizCode.FORBIDDEN, "账号已停用，请联系管理员")

        token = create_access_token(user_id=user.id, role_code=user.role_code, real_name=user.real_name)
        return token, user

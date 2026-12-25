"""口令与令牌：安全相关的原语都收在这里。

两件事互不相关，但都属于"绝不能写错"的范畴：
1. 口令散列（bcrypt）——只存散列，永不解密，验证靠"重算再比对"。
2. 令牌签发（JWT）——服务端不存会话，靠签名保证令牌没被篡改。
"""

from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.exceptions import BizError
from app.core.response import BizCode

_settings = get_settings()

# bcrypt 的硬限制：算法只处理前 72 字节，超出部分会被忽略（新旧库行为不同，
# 5.x 直接报错）。超长口令必须显式拒绝，否则会出现"口令前半段相同就能登录"。
_BCRYPT_MAX_BYTES = 72

# 成本因子 10：约 50~100ms 算一次。故意让他慢——攻击者爆破时每秒只能试十几次，
# 防御方一次登录多等几十毫秒完全无感。调低会削弱抗爆破能力。
_BCRYPT_ROUNDS = 10


def _to_bytes(plain: str) -> bytes:
    raw = plain.encode("utf-8")
    if len(raw) > _BCRYPT_MAX_BYTES:
        # 注意：中文一个字占 3 字节，24 个汉字就超限了，不能只看字符数
        raise BizError(BizCode.PARAM_ERROR, "口令过长（bcrypt 最多处理 72 字节）")
    return raw


def hash_password(plain: str) -> str:
    """生成散列，形如 `$2b$10$...`（固定 60 字符）。

    salt 由 gensalt 随机生成并嵌在散列里，所以同一个口令两次散列结果不同——
    这能防止"两个用户口令相同、散列也相同"被一眼看出来。
    """
    return bcrypt.hashpw(_to_bytes(plain), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)).decode()


def verify_password(plain: str, hashed: str) -> bool:
    """校验口令。

    bcrypt.checkpw 会从散列里取出 salt 重新算一遍再比对（恒定时间比较），
    不是简单的字符串相等，所以不存在"比较到第几位就返回"的时序泄露。
    """
    try:
        return bcrypt.checkpw(_to_bytes(plain), hashed.encode())
    except (ValueError, TypeError):
        # 库里存的不是合法 bcrypt 串（历史脏数据/被手工改过）：
        # 当作验证失败，而不是让它冒成 500
        return False


def create_access_token(user_id: int, role_code: str, real_name: str) -> str:
    """签发访问令牌。

    载荷里只放"身份与角色"这类不敏感、且短期有效的信息：
        sub  用户 id（JWT 规范要求是字符串，所以用 str()，解析时再转回来）
        role 角色码，用于免查库做粗粒度鉴权（细粒度仍以数据库为准）
        name 姓名，纯展示用
        exp  过期时间戳（UTC），PyJWT 会自动校验
        iat  签发时间，排查"这个 token 是哪次登录发的"
    绝不放口令、手机号等敏感信息——JWT 只是签名不是加密，
    任何人 base64 解开就能读到内容。
    """
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "role": role_code,
        "name": real_name,
        "iat": now,
        "exp": now + timedelta(minutes=_settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, _settings.jwt_secret, algorithm=_settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    """校验签名与有效期，通过则返回载荷。

    两种情况都翻译成 1002（未登录/令牌失效），前端统一跳到登录页：
    - 过期：签名有效但 exp 已过
    - 非法：签名不对（被改过）、算法不符、格式错乱
    """
    try:
        return jwt.decode(token, _settings.jwt_secret, algorithms=[_settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise BizError(BizCode.UNAUTHORIZED, "登录已过期，请重新登录") from exc
    except jwt.InvalidTokenError as exc:
        raise BizError(BizCode.UNAUTHORIZED, "登录令牌无效") from exc

"""口令与令牌的单元测试：不依赖数据库，纯逻辑验证。

SEED_HASH 是 db/01_user_config.sql 里给 5 个演示账号写入的真实散列，
用它做断言等于顺手验证了"Python 的 bcrypt 能校验 MySQL 里存的散列"。
"""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import get_settings
from app.core.exceptions import BizError
from app.core.response import BizCode
from app.core.security import create_access_token, decode_token, hash_password, verify_password

SEED_HASH = "$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6"


def test_seed_hash_matches_demo_password():
    """演示账号口令 123456 能通过校验，改一个字符就不行。"""
    assert verify_password("123456", SEED_HASH) is True
    assert verify_password("1234567", SEED_HASH) is False
    assert verify_password("", SEED_HASH) is False


def test_hash_is_salted():
    """同一口令两次散列结果不同（salt 随机），但都能校验通过。"""
    first = hash_password("123456")
    second = hash_password("123456")
    assert first != second
    assert verify_password("123456", first)
    assert verify_password("123456", second)


def test_broken_hash_returns_false():
    """库里的散列被手工改坏时，应返回 False 而不是抛异常导致 500。"""
    assert verify_password("123456", "not-a-bcrypt-hash") is False


def test_overlong_password_rejected():
    """30 个汉字 = 90 字节，超过 bcrypt 的 72 字节上限，必须显式拒绝。"""
    with pytest.raises(BizError) as err:
        hash_password("中" * 30)
    assert err.value.code == BizCode.PARAM_ERROR


def test_token_roundtrip():
    token = create_access_token(user_id=7, role_code="ADMIN", real_name="系统管理员")
    payload = decode_token(token)
    # sub 是字符串（JWT 规范要求），业务侧再转 int
    assert payload["sub"] == "7"
    assert payload["role"] == "ADMIN"
    assert payload["name"] == "系统管理员"
    assert "exp" in payload and "iat" in payload


def test_expired_token_rejected():
    settings = get_settings()
    expired = jwt.encode(
        {"sub": "1", "exp": datetime.now(UTC) - timedelta(seconds=1)},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(BizError) as err:
        decode_token(expired)
    assert err.value.code == BizCode.UNAUTHORIZED
    assert "过期" in err.value.message


def test_tampered_token_rejected():
    """改动签名部分 → 签名校验失败 → 1002。"""
    token = create_access_token(user_id=1, role_code="ADMIN", real_name="x")
    tampered = token[:-4] + ("abcd" if token[-4:] != "abcd" else "efgh")
    with pytest.raises(BizError) as err:
        decode_token(tampered)
    assert err.value.code == BizCode.UNAUTHORIZED

"""系统参数（sys_config）的只读访问。

为什么不建 ORM 模型？
sys_config 是"键值参数表"，没有固定列语义（config_key / config_value / remark），
把它映射成实体类不会带来任何好处，反而会让"读一个阈值"这种动作显得很重。
但业务确实需要读参数（临期阈值、退货回可售所需剩余效期），
所以集中在这里，用一条只读 SQL 取单键，并统一处理"取不到/不是数字"的退化。

为什么不做缓存？
这些参数一年改不了几次，但每次业务只查一两个键（一次主键索引查找，微秒级）。
为了微秒级收益引入缓存失效逻辑，反而多一处可能读到旧值的地方。
"""

from sqlalchemy import text
from sqlalchemy.orm import Session


class SysConfigRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, key: str) -> str | None:
        return self.db.scalar(
            text("SELECT config_value FROM sys_config WHERE config_key = :k"), {"k": key}
        )

    def get_int(self, key: str, default: int) -> int:
        """取整数参数；缺失或不是整数时退回默认值，保证接口永远可用。"""
        value = self.get(key)
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

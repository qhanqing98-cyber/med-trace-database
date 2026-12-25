"""ORM 公共基类：声明根 + 时间戳混入。

Mixin（混入）解决的是"25 张表每张都有 created_at / updated_at"的重复。
如果每个类都抄一遍这两行，改一处就得改 25 处；抽成 mixin 后
`class User(Base, TimestampMixin)` 一行就继承到。
"""

from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """所有 ORM 类的根。

    DeclarativeBase 是 SQLAlchemy 2.x 的写法。它的核心价值是提供 `metadata`：
    所有继承它的类会自动把自己的表登记进 `Base.metadata`，
    用于反射、生成迁移脚本、以及像 `Base.metadata.tables` 这样一次性遍历所有表。
    """


class CreatedAtMixin:
    """只有创建时间的表用它。

    主数据里 supplier / customer / warehouse / location 都只有 created_at 没有
    updated_at（这些是"建了就不太改"的档案），所以不能硬套 TimestampMixin，
    否则 ORM 会去找一个不存在的列，查询直接报 Unknown column。
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        comment="创建时间",
    )


class TimestampMixin(CreatedAtMixin):
    """创建时间 + 更新时间（drug、sys_user 这类需要留改动痕迹的表）。

    server_default=func.now() 表示"由数据库填默认值"，而不是 Python 算时间。
    好处是所有实例（包括手工 SQL、存储过程）写入时时间口径完全一致，
    不会出现应用服务器时区和数据库时区打架的问题。

    updated_at 的 `ON UPDATE CURRENT_TIMESTAMP` 写在建表 DDL 里，
    由 MySQL 自己维护；ORM 端不再重复声明，避免两边规则不一致。
    """

    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        comment="更新时间",
    )

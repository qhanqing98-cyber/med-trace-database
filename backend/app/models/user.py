"""sys_user 表的 ORM 映射。

对照 db/01_user_config.sql：
    id BIGINT UNSIGNED PK AUTO_INCREMENT
    username VARCHAR(50) UNIQUE
    password_hash VARCHAR(100)   ← bcrypt 散列固定 60 字符，留出余量
    real_name VARCHAR(50)
    role_code VARCHAR(20) CHECK IN ('PURCHASER','WAREHOUSE','SALES','QA','ADMIN')
    status TINYINT 1 启用 / 0 停用

注意密码字段只存散列，任何时候都不允许把明文写进这张表，
所以 Pydantic 出参里也永远不包含它（第 5 步会体现）。
"""

from sqlalchemy import String
from sqlalchemy.dialects.mysql import BIGINT, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class User(Base, TimestampMixin):
    __tablename__ = "sys_user"

    # 用 MySQL 方言的 BIGINT 而不是通用 BigInteger，是为了把 unsigned 写对：
    # 类型不一致时 SQLAlchemy 生成的 DDL 会和外键列对不上（虽然本项目不建表，
    # 但保持与库一致能让类型推导、IDE 提示都准确）
    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)

    username: Mapped[str] = mapped_column(String(50), unique=True, comment="登录账号")
    password_hash: Mapped[str] = mapped_column(String(100), comment="bcrypt 散列")
    real_name: Mapped[str] = mapped_column(String(50), comment="真实姓名")
    role_code: Mapped[str] = mapped_column(String(20), comment="角色码")
    status: Mapped[int] = mapped_column(TINYINT, default=1, comment="1 启用 0 停用")

    @property
    def is_active(self) -> bool:
        """账号是否启用。写成属性而不是到处比较 `user.status == 1`，
        以后 status 语义扩展（比如 2=锁定）只需要改这一处。"""
        return self.status == 1

    def __repr__(self) -> str:
        """调试用：打印对象时只显示可公开字段，绝不带 password_hash。"""
        return f"<User id={self.id} username={self.username} role={self.role_code}>"

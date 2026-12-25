"""用户表的数据访问。"""

from sqlalchemy import select

from app.models.user import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository):
    model = User

    def get_by_username(self, username: str) -> User | None:
        """按账号查用户。

        username 上有唯一索引 uk_sys_user_username，这条查询走索引，
        等值条件 + 唯一键是最理想的情况。
        参数用绑定变量传（select().where(User.username == username) 会自动参数化），
        不存在 SQL 注入。
        """
        return self.db.scalar(select(User).where(User.username == username))

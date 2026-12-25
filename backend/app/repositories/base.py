"""仓储基类：把"按主键取一条"和"分页查询"这两件重复率最高的事收敛到一处。

为什么要有 repository 这一层，而不是在路由里直接 `db.query(...)`？
1. 分页参数（默认 20 / 上限 200）只在这里实现一次，所有列表接口口径一致，
   不会出现"这个接口能拉全表、那个接口不行"。
2. 路由/service 里完全没有 SQL 痕迹，换数据库、加缓存只改这一层。
3. 数据访问的写法（是否加行锁、是否批量预取）集中可控，避免 N+1 各处开花。
"""

from typing import Any, Sequence

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import BizError
from app.core.response import BizCode
from app.models.base import Base

# 与 AGENT.md 第 6 条一致：默认 20，上限 200
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 200


class BaseRepository:
    """所有仓储的父类。

    子类只需要声明 `model`，就自动拥有 get / get_or_404 / paginate：
        class UserRepository(BaseRepository):
            model = User
    """

    model: type[Base]

    def __init__(self, db: Session) -> None:
        # 会话由依赖注入传进来，仓储自己绝不 new Session——
        # 否则一个请求里会出现多个事务，回滚时只能回滚一半
        self.db = db

    # ------------------------------------------------------------------
    # 单条读取
    # ------------------------------------------------------------------
    def get(self, pk: int) -> Any | None:
        """按主键取一条，取不到返回 None。

        Session.get 优先查身份映射（同一请求里已加载过的对象不会重复查库），
        比 `select().where(id==pk)` 更省一次往返。
        """
        return self.db.get(self.model, pk)

    def get_or_404(self, pk: int, label: str = "资源") -> Any:
        """按主键取一条，取不到直接抛业务异常（2001）。

        很多 service 的第一行都是"先确认这东西存在"，封装后省掉大量
        if obj is None: raise ... 的样板代码，也避免有人忘了判断导致后面的
        AttributeError 变成 500。
        """
        obj = self.get(pk)
        if obj is None:
            raise BizError(BizCode.NOT_FOUND, f"{label}不存在：id={pk}")
        return obj

    # ------------------------------------------------------------------
    # 分页
    # ------------------------------------------------------------------
    def paginate(
        self,
        stmt: Select,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> tuple[Sequence[Any], int, int, int]:
        """对任意 select 语句分页，返回 (本页数据, 总数, 页码, 每页条数)。

        页码与每页条数会先被"驯服"：负数、0、超上限都不报错而是收敛到合法区间。
        这样前端传什么都不会拖垮数据库——`page_size=100000` 会被压回 200。
        """
        page = max(1, page)
        page_size = min(max(1, page_size), MAX_PAGE_SIZE)

        # 统计总数：把原语句包成子查询再 count。
        # 为什么不直接 count(表)? 因为原语句可能带 JOIN / WHERE / GROUP BY，
        # 只有包成子查询才能保证"统计的就是这一屏要展示的那批数据"。
        # order_by(None) 去掉排序：COUNT 与顺序无关，排序纯属白算（大表上很贵）。
        count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
        total = self.db.scalar(count_stmt) or 0

        # 只在需要时才查数据页：total=0 时没必要再往返一次
        if total == 0:
            return [], 0, page, page_size

        rows = self.db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
        return rows, total, page, page_size

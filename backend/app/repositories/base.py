"""仓储基类：把"按主键取一条"和"分页查询"这两件重复率最高的事收敛到一处。

为什么要有 repository 这一层，而不是在路由里直接 `db.query(...)`？
1. 分页参数（默认 20 / 上限 200）只在这里实现一次，所有列表接口口径一致，
   不会出现"这个接口能拉全表、那个接口不行"。
2. 路由/service 里完全没有 SQL 痕迹，换数据库、加缓存只改这一层。
3. 数据访问的写法（是否加行锁、是否批量预取）集中可控，避免 N+1 各处开花。
"""

from typing import Any, Sequence

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import BizError
from app.core.response import BizCode
from app.models.base import Base

# 与 AGENT.md 第 6 条一致：默认 20，上限 200
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 200


def prefix_pattern(keyword: str) -> str:
    """把用户输入的关键字转成安全的 `xx%` 前缀模式。

    为什么是前缀（`LIKE 'xx%'`）而不是两边模糊（`LIKE '%xx%'`）？
    B+ 树索引只能按"开头"定位，前面一带通配符索引直接失效，
    变成逐行扫描——10 万条药品时一次查询就能卡住接口（AGENT.md 第 6 条禁止）。

    为什么要转义？用户输入一个 `%` 会匹配全部数据，`_` 会匹配任意单字符。
    反斜杠必须**先**转，否则会把后面补的转义符再转一次。
    多列 OR 查询与跨表查询（如库存台账）共用这一个函数，口径才能一致。
    """
    safe = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{safe}%"


class BaseRepository:
    """所有仓储的父类。

    子类只需要声明 `model`，就自动拥有 get / get_or_404 / paginate：
        class UserRepository(BaseRepository):
            model = User
    """

    model: type[Base]

    # 子类声明"关键字匹配哪几列"，例如 (Supplier.code, Supplier.name)。
    # 声明为空元组表示这张表不支持关键字搜索。
    search_columns: tuple[Any, ...] = ()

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

    def paginate_rows(
        self,
        stmt: Select,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> tuple[Sequence[Any], int, int, int]:
        """对"多列查询"分页，返回 (Row 列表, 总数, 页码, 每页条数)。

        为什么不能复用上面的 paginate？它用的是 `db.scalars()`，
        scalars 只取结果集的**第一列**——那是给"整行实体"用的；
        库存台账这类 JOIN 出来的展示行有十几列，必须用 `db.execute().all()`
        才能拿到整行。传错方法会得到一堆 int（第一列 id），
        这是个很隐蔽的坑，所以单独成一个方法，名字就写明用途。
        """
        page = max(1, page)
        page_size = min(max(1, page_size), MAX_PAGE_SIZE)

        count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
        total = self.db.scalar(count_stmt) or 0
        if total == 0:
            return [], 0, page, page_size

        rows = self.db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()
        return rows, total, page, page_size

    # ------------------------------------------------------------------
    # 列表查询（关键字 + 状态筛选）
    # ------------------------------------------------------------------
    def list_stmt(
        self,
        *,
        keyword: str | None = None,
        status: int | None = None,
        extra_filters: Sequence[Any] = (),
    ) -> Select:
        """拼一条"列表查询"语句，交给 paginate 执行。

        统一在这里实现有三个好处：
        - 排序规则一致（新数据在前），前端不用关心；
        - keyword 一律前缀匹配，天然走索引；
        - 参数全部走绑定变量，不存在拼接 SQL。

        为什么必须前缀匹配（`LIKE 'xx%'`）而不是两边模糊（`LIKE '%xx%'`）？
        因为 B+ 树索引只能按"开头"定位，前面一带通配符，索引直接失效，
        变成逐行扫描——10 万条药品时一次查询就能卡住接口（AGENT.md 第 6 条禁止）。
        """
        stmt = select(self.model).order_by(self.model.id.desc())

        if status is not None:
            stmt = stmt.where(self.model.status == status)

        if keyword:
            # 转义用户输入里的通配符，否则输入一个 "%" 会匹配全部数据
            pattern = prefix_pattern(keyword)
            conditions = [col.like(pattern, escape="\\") for col in self.search_columns]
            if conditions:
                # or_：任一列命中即返回。多列 OR 时每列各自走自己的索引
                stmt = stmt.where(or_(*conditions))

        # 各实体特有的过滤条件（如"只看某个仓库下的库位"）由子类传入
        for condition in extra_filters:
            stmt = stmt.where(condition)

        return stmt

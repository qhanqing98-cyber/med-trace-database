"""数据库连接层：engine（连接池）+ Session（工作单元）+ 依赖注入函数。

先把三个概念分清，后面所有代码都建立在这之上：

- Engine：进程级单例。它不存业务数据，只负责维护一个连接池。
  "池"的意义：建立 TCP 连接 + MySQL 认证很贵（毫秒级），
  每个请求都新建连接会把性能吃掉；池子把连接复用起来，
  池满时新请求排队，天然起到限流作用。
- Session：一次请求 / 一个事务的工作单元。它负责攒 SQL、缓存实体、
  管理事务边界，**不是**数据库连接的等价物。
- 连接：执行 SQL 时才从池里借一条，用完归还。Session 关闭即归还。

读代码时记住一句话：engine 全局只有一个，Session 每个请求一个。
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_settings = get_settings()

# ---------------------------------------------------------------------------
# engine：整个进程只创建一次（模块导入时）。重复创建会各自开一套连接池，
# 把 MySQL 的 max_connections 迅速耗光，这是新手最常见的坑之一。
# ---------------------------------------------------------------------------
engine = create_engine(
    _settings.database_url,
    echo=_settings.db_echo,  # true 时把每条 SQL 打到控制台，排查 N+1 很有用
    # --- 隔离级别：READ COMMITTED ---
    # MySQL 默认是 REPEATABLE READ：事务在第一次普通 SELECT 时建立快照，
    # 之后所有普通 SELECT 都读这个快照。这对"提交销售单时统计已分配量"
    # 是致命的——两个并发提交都会读到加锁前的旧数据，于是双双通过校验、
    # 同一批货被卖两遍（实测：10 张单同时提交，本应只成功 4 张，结果 10 张全过）。
    #
    # 改成 READ COMMITTED 后，每条语句都读最新已提交数据，再配合
    # `SELECT ... FOR UPDATE`（批次行锁），"读余额 → 算占用 → 判断 → 落状态"
    # 才真正串行。RC 同时减少间隙锁、降低死锁概率，是 Web 应用更常见的选型。
    # 代价：同一事务内两次查同一行可能得到不同结果（不可重复读）——
    # 本项目的"读-判-写"都在同一个加锁区间内完成，不依赖该性质。
    isolation_level="READ COMMITTED",
    # --- 连接池容量 ---
    pool_size=10,      # 常驻连接数：应用空闲时也保留这么多条，避免冷启动抖动
    max_overflow=20,   # 峰值可临时多借 20 条，超过则等连接归还（最多 pool_timeout 秒）
    pool_timeout=30,   # 借不到连接时最多等 30 秒，超时抛 TimeoutError 而不是无限挂住
    # --- 连接存活 ---
    # MySQL 默认 wait_timeout = 8 小时，超时后会单方面断开空闲连接。
    # 池子里若留着这种"看起来还活着、其实已死"的连接，下一次查询就会报
    # "MySQL server has gone away"。下面两项是标准解法：
    pool_pre_ping=True,   # 借出前先发一个轻量 ping，失败的连接直接丢弃重建
    pool_recycle=1800,    # 连接存活满 30 分钟就主动回收，早于 MySQL 的 8 小时
)

# ---------------------------------------------------------------------------
# Session 工厂
# ---------------------------------------------------------------------------
SessionLocal = sessionmaker(
    bind=engine,
    # autoflush=False：不自动把内存中的改动刷给数据库。
    # 目的是让"写"发生在代码显式调 flush/commit 的那一行，
    # 事务边界清晰，出问题时能一眼定位是谁把数据写进去了。
    autoflush=False,
    # expire_on_commit=False：commit 之后不把实体的属性标记为"过期"。
    # 默认行为下，commit 后再读 obj.name 会触发一次补查询（N+1 的隐形来源）；
    # 关掉后可以直接用刚提交的对象返回给接口，省一次往返。
    expire_on_commit=False,
)


def get_db() -> Iterator[Session]:
    """FastAPI 依赖：每个请求一个 Session，请求结束自动归还连接。

    用法：`def api(db: Session = Depends(get_db))`。

    注意这里**不做 commit**。事务提交由 service 层显式控制
    （AGENT.md 第 4 条：一个业务动作一个事务），
    依赖函数只负责兜底回滚和归还连接——因为 FastAPI 无法区分
    "校验失败要回滚"和"成功要提交"，把提交权交给业务代码才安全。
    """
    db = SessionLocal()
    try:
        yield db  # 把 Session 交给路由/服务使用
    except Exception:
        # 任何未处理异常都回滚，避免半截事务把脏数据留在库里
        db.rollback()
        raise  # 原样抛出，交给全局异常处理（第 3 步实现）
    finally:
        # 无论成功、失败还是客户端断开，都必须关闭，否则连接泄漏，
        # 跑一阵子后池子耗尽，所有请求都卡在等连接上
        db.close()


@contextmanager
def transaction(db: Session) -> Iterator[Session]:
    """写操作的统一事务边界：成功自动 commit，异常自动 rollback。

    为什么不直接写 `with db.begin()`？因为**会话里可能已经有事务了**。
    SQLAlchemy 是"自动开启"的：第一次执行 SELECT 就开始一个事务，
    一直持续到 commit/rollback。而每个需要登录的请求在鉴权阶段
    （get_current_user 查了一次 sys_user）就已经开好了事务，
    此时再调用 db.begin() 会抛 InvalidRequestError: a transaction is already begun。

    所以这里先判断：如果已有事务，说明它是鉴权用的只读事务，
    直接 commit 结束掉（只读提交没有副作用），再开一个干净的写事务。
    这样既保留了"一个业务动作一个事务"的语义，又不会被前置查询绊倒。
    """
    if db.in_transaction():
        db.commit()
    with db.begin():
        yield db

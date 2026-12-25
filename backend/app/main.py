"""应用入口：把配置、路由、生命周期钩子装配成一个可运行的 FastAPI 应用。

各层的关系一句话说完：
main.py 只做"装配"，不含任何业务逻辑；业务在 services，
查询在 repositories，路由只做转发。所以这个文件会一直很短。
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.auth import router as auth_router
from app.api.v1.finance import router as finance_router
from app.api.v1.health import router as health_router
from app.api.v1.inbound import router as inbound_router
from app.api.v1.inventory import router as inventory_router
from app.api.v1.masterdata import router as masterdata_router
from app.api.v1.purchase import router as purchase_router
from app.api.v1.recall import router as recall_router
from app.api.v1.report import router as report_router
from app.api.v1.returns import router as returns_router
from app.api.v1.sales import router as sales_router
from app.core.config import get_settings
from app.core.db import engine
from app.core.exceptions import register_exception_handlers
from app.core.response import trace_id_middleware

# 日志格式：时间 + 级别 + 模块名 + 消息。
# 有了模块名，报错时能直接看出是哪个文件打出来的。
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("medtrace")

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """生命周期钩子：yield 之前是启动，之后是关闭。

    为什么用 lifespan 而不是旧的 @app.on_event？
    on_event 已在新版 FastAPI 中废弃，lifespan 支持 async 上下文，
    并且启动/关闭写在同一个函数里，谁开的资源谁关，不容易漏。

    注意：这里**不**去连数据库。engine 是懒连接的——第一次执行 SQL
    时才真正建连接，这样即使数据库没起来，应用也能启动并返回
    "degraded"，而不是启动失败一片黑屏。
    """
    logger.info("应用启动：%s", settings.app_name)
    logger.info("运行配置：%s", settings.describe())
    yield
    # 关闭时释放连接池：把池里的连接全部关掉并通知 MySQL，
    # 避免进程退出后数据库端残留一批"半死"连接占着 max_connections
    engine.dispose()
    logger.info("应用已关闭，数据库连接池已释放")


app = FastAPI(
    title=settings.app_name,
    description="药品批次购销与质量追溯管理系统 · 后端接口",
    version="0.1.0",
    lifespan=lifespan,
)

# 中间件：给每个请求发一个 trace_id，并回写响应头。
# 注册得越早，包裹得越靠外，所以放在异常处理器之前。
app.middleware("http")(trace_id_middleware)

# 全局异常处理：业务异常、参数校验、数据库约束、兜底 500 全部转成统一信封
register_exception_handlers(app)

# 接口统一挂在 /api/v1 下：以后要出 /api/v2 时老客户端不受影响
app.include_router(health_router, prefix=settings.api_prefix)
app.include_router(auth_router, prefix=settings.api_prefix)
app.include_router(masterdata_router, prefix=settings.api_prefix)
app.include_router(purchase_router, prefix=settings.api_prefix)
app.include_router(inbound_router, prefix=settings.api_prefix)
app.include_router(inventory_router, prefix=settings.api_prefix)
app.include_router(sales_router, prefix=settings.api_prefix)
app.include_router(returns_router, prefix=settings.api_prefix)
app.include_router(recall_router, prefix=settings.api_prefix)
app.include_router(report_router, prefix=settings.api_prefix)
app.include_router(finance_router, prefix=settings.api_prefix)

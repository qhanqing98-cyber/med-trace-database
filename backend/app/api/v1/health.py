"""健康检查：给"服务活着吗、数据库通吗"提供一个不用登录就能查的探针。

为什么第一个接口先做它？
1. 它把"应用 → 连接池 → MySQL"这条链路一次性验证完，
   后面任何接口报错，至少能先排除"压根连不上库"。
2. 部署脚本、前端联调、答辩演示都可以先打一枪这个接口确认环境正常。
"""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.response import success

router = APIRouter(tags=["系统"])


@router.get("/health", summary="健康检查（含数据库连通性）")
def health(db: Session = Depends(get_db)) -> dict:
    """执行 SELECT 1 与 SELECT VERSION() 探测数据库。

    这里用 `def`（同步）而不是 `async def`：PyMySQL 是同步驱动，
    放在 async 函数里会阻塞事件循环，反而拖慢所有并发请求。
    FastAPI 会把同步路由丢进线程池执行，这里才是正确用法。
    """
    settings = get_settings()

    try:
        # text() 包一层，避免 SQLAlchemy 把裸字符串当列名解析
        db.execute(text("SELECT 1"))
        # VERSION() 返回当前 MySQL 版本，用于确认连的是 8.4 而不是别的实例
        mysql_version = db.execute(text("SELECT VERSION()")).scalar_one()
        db_status = "up"
    except Exception as exc:  # 探针本身不应该 500，把原因带回去更有用
        mysql_version = None
        db_status = f"down: {type(exc).__name__}"

    # 统一信封：{code, message, data, trace_id}
    return success(
        {
            "status": "ok" if db_status == "up" else "degraded",
            "app": settings.app_name,
            "env": settings.app_env,
            "db": {
                "status": db_status,
                "host": settings.db_host,
                "database": settings.db_name,
                "version": mysql_version,
            },
        }
    )

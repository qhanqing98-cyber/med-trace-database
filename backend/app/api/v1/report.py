"""报表接口：收发存、购销毛利、批次追溯、质量看板、应收实收。

五个接口全部只读，权限给"需要看数的角色"（不限定单个岗位）——报表是共享
视图，不该因为换了个岗位就看不到自己参与过的单据。

日期参数一律用 `date`（YYYY-MM-DD），服务端转成左闭右开区间 [from, to+1)：
前端只选日期，不该关心时分秒；跨天边界的归属由服务端统一决定。
"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.core.response import success
from app.models.user import User
from app.services.report import ReportService

router = APIRouter(tags=["报表"])

READ_ROLES = ("ADMIN", "PURCHASER", "WAREHOUSE", "SALES", "QA")
# 应收实收涉及财务口径，只给管理员与销售（对账的人）
FINANCE_VIEW_ROLES = ("ADMIN", "SALES")


def _default_range() -> tuple[date, date]:
    """不传日期时默认最近 30 天（含今天）。"""
    today = date.today()
    return today - timedelta(days=29), today


@router.get("/reports/stock-flow", summary="收发存报表（按期初期末与流水对平）")
def stock_flow(
    date_from: date | None = Query(None, description="起始日期（含），默认 29 天前"),
    date_to: date | None = Query(None, description="结束日期（含），默认今天"),
    drug_id: int | None = Query(None, ge=1, description="只看某个药品"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    default_from, default_to = _default_range()
    data = ReportService(db).stock_flow(
        date_from or default_from, date_to or default_to, drug_id
    )
    return success(data)


@router.get("/reports/turnover", summary="购销与毛利报表")
def turnover(
    date_from: date | None = Query(None, description="起始日期（含），默认 29 天前"),
    date_to: date | None = Query(None, description="结束日期（含），默认今天"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    default_from, default_to = _default_range()
    data = ReportService(db).turnover(date_from or default_from, date_to or default_to)
    return success(data)


@router.get("/reports/trace/batch/{batch_id}", summary="批次全链路追溯")
def batch_trace(
    batch_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    data = ReportService(db).trace(batch_id)
    return success(data.model_dump())


@router.get("/reports/quality", summary="质量看板（临期/过期/冻结/召回）")
def quality(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    data = ReportService(db).quality()
    return success(data.model_dump())


@router.get("/reports/receivables", summary="应收实收报表")
def receivables(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*FINANCE_VIEW_ROLES)),
) -> dict:
    return success(ReportService(db).receivables())

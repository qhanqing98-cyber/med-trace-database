"""退货与质检接口。

两条写入口对应退货的两个阶段，权限也不同：

- `POST /returns` 登记退货：销售把客户要退的货录进来（ADMIN / SALES）；
- `POST /returns/{id}/inspect` 质检裁决：质检员决定回可售还是隔离（ADMIN / QA）。

**为什么登记和裁决要分开两个人？**
登记的人希望货能卖（业绩），裁决的人要对质量负责。如果同一个人既能登记
又能判合格，等于自己给自己开绿灯——四眼原则（two-person rule）是质量体系
的底线，也正好对应两个角色。

裁决接口没有单独的"结案"接口：一次裁决即结案（CLOSED），
qc_result 保留"判了什么"，列表按 qc_result 也能筛出合格/不合格。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.core.response import page_data, success
from app.models.user import User
from app.schemas.common import PageQuery
from app.schemas.returns import (
    ReturnInspectIn,
    ReturnStatus,
    SalesReturnCreate,
    SalesReturnOut,
)
from app.services.returns import SalesReturnService

router = APIRouter(tags=["退货与质检"])

READ_ROLES = ("ADMIN", "PURCHASER", "WAREHOUSE", "SALES", "QA")
SALES_ROLES = ("ADMIN", "SALES")  # 登记退货
QC_ROLES = ("ADMIN", "QA")  # 质检裁决


@router.get("/returns", summary="退货单分页列表")
def list_returns(
    query: PageQuery = Depends(),
    status: ReturnStatus | None = Query(None, description="按单据状态筛选"),
    customer_id: int | None = Query(None, ge=1, description="按客户筛选"),
    so_id: int | None = Query(None, ge=1, description="按原销售单筛选"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    rows, total, page, page_size = SalesReturnService(db).list_page(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        status=status,
        customer_id=customer_id,
        so_id=so_id,
    )
    items = [SalesReturnOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))


@router.get("/returns/{return_id}", summary="退货单详情")
def get_return(
    return_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    record = SalesReturnService(db).get_detail(return_id)
    return success(SalesReturnOut.model_validate(record).model_dump())


@router.post("/returns", summary="登记退货（货进冻结，待检）")
def create_return(
    payload: SalesReturnCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*SALES_ROLES)),
) -> dict:
    record = SalesReturnService(db).create(payload, user.id)
    return success(
        SalesReturnOut.model_validate(record).model_dump(), message="退货已登记，等待质检"
    )


@router.post("/returns/{return_id}/inspect", summary="质检裁决（放行回可售 / 转隔离）")
def inspect_return(
    return_id: int,
    payload: ReturnInspectIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*QC_ROLES)),
) -> dict:
    record = SalesReturnService(db).inspect(return_id, payload, user.id)
    return success(
        SalesReturnOut.model_validate(record).model_dump(),
        message="质检已裁决" if record.qc_result == "PASS" else "已判不合格并隔离",
    )

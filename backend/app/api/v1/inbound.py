"""验收入库接口。

两个写接口的语义差别必须先讲明白，否则前端很容易做错交互：

- `POST /inbounds`：建**草稿**。只校验"这单说不说得通"（到货单状态、库位归属、
  批次与药品是否匹配），不动任何库存；
- `POST /inbounds/{id}/confirm`：**确认记账**。加库存余额、写库存流水、
  推进累计到货量、改三张单据状态，全在一个事务里。

所以界面上"保存"与"确认入库"必须是两个按钮，中间允许改批次/库位。

权限：验收是仓管（WAREHOUSE）与管理员（ADMIN）的职责；采购、质检可查看。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.core.response import page_data, success
from app.models.user import User
from app.schemas.common import PageQuery
from app.schemas.inbound import InboundCreate, InboundDetailOut, InboundOut
from app.services.inbound import InboundService

router = APIRouter(tags=["验收入库"])

READ_ROLES = ("ADMIN", "PURCHASER", "WAREHOUSE", "SALES", "QA")
WAREHOUSE_ROLES = ("ADMIN", "WAREHOUSE")


@router.get("/inbounds", summary="入库单分页列表")
def list_inbounds(
    query: PageQuery = Depends(),
    status: str | None = Query(None, pattern="^(DRAFT|CONFIRMED|CANCELLED)$", description="入库单状态"),
    arrival_id: int | None = Query(None, ge=1, description="按到货单筛选"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    rows, total, page, page_size = InboundService(db).list_page(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        status=status,
        arrival_id=arrival_id,
    )
    items = [InboundOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))


@router.get("/inbounds/{inbound_id}", summary="入库单详情（含明细）")
def get_inbound(
    inbound_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    inbound = InboundService(db).get_detail(inbound_id)
    return success(InboundDetailOut.model_validate(inbound).model_dump())


@router.post("/inbounds", summary="建验收入库草稿（不动库存）")
def create_inbound(
    payload: InboundCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WAREHOUSE_ROLES)),
) -> dict:
    inbound = InboundService(db).create(payload, user.id)
    return success(InboundDetailOut.model_validate(inbound).model_dump(), message="入库单已创建（草稿）")


@router.post("/inbounds/{inbound_id}/confirm", summary="确认入库（写库存与流水）")
def confirm_inbound(
    inbound_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WAREHOUSE_ROLES)),
) -> dict:
    inbound = InboundService(db).confirm(inbound_id, user.id)
    return success(InboundDetailOut.model_validate(inbound).model_dump(), message="入库已确认")

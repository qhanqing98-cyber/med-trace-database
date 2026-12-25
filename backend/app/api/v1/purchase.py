"""采购与到货接口。

路由只做三件事：拆参数、调服务、组装响应——不写业务判断（AGENT.md 第 4 条）。
所以这个文件里看不到"状态能不能改""数量够不够"，
那些判断都在 services/purchase.py 与 services/inbound.py 里。

权限按职责分：
- 看：五个角色都能看（仓管要看到货单、质检要看采购内容）；
- 采购单的建/提交/取消：ADMIN + PURCHASER（采购员的活）；
- 到货登记：ADMIN + WAREHOUSE（货是仓管收的）。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.core.response import page_data, success
from app.models.user import User
from app.schemas.common import PageQuery
from app.schemas.inbound import ArrivalCreate, ArrivalOut
from app.schemas.purchase import (
    PurchaseOrderCreate,
    PurchaseOrderDetailOut,
    PurchaseOrderOut,
    PurchaseStatus,
)
from app.services.inbound import ArrivalService
from app.services.purchase import PurchaseOrderService

router = APIRouter(tags=["采购与到货"])

# 读权限：采购单是业务凭证，仓管（收货）、质检（查来源）都需要看
READ_ROLES = ("ADMIN", "PURCHASER", "WAREHOUSE", "SALES", "QA")
BUYER_ROLES = ("ADMIN", "PURCHASER")
RECEIVER_ROLES = ("ADMIN", "WAREHOUSE")


# ---------------------------------------------------------------------------
# 采购订单
# ---------------------------------------------------------------------------
@router.get("/purchase-orders", summary="采购单分页列表")
def list_purchase_orders(
    query: PageQuery = Depends(),
    status: PurchaseStatus | None = Query(None, description="按单据状态筛选"),
    supplier_id: int | None = Query(None, ge=1, description="按供应商筛选"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    rows, total, page, page_size = PurchaseOrderService(db).list_page(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        status=status,
        supplier_id=supplier_id,
    )
    # 列表用轻量出参（不含明细），避免 20 条单各自再查一次明细
    items = [PurchaseOrderOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))


@router.get("/purchase-orders/{po_id}", summary="采购单详情（含明细）")
def get_purchase_order(
    po_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    order = PurchaseOrderService(db).get_detail(po_id)
    return success(PurchaseOrderDetailOut.model_validate(order).model_dump())


@router.post("/purchase-orders", summary="新建采购单（草稿）")
def create_purchase_order(
    payload: PurchaseOrderCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*BUYER_ROLES)),
) -> dict:
    # 制单人取当前登录用户，绝不接受前端传 created_by
    order = PurchaseOrderService(db).create(payload, user.id)
    return success(PurchaseOrderDetailOut.model_validate(order).model_dump(), message="采购单已创建")


@router.post("/purchase-orders/{po_id}/submit", summary="提交采购单")
def submit_purchase_order(
    po_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*BUYER_ROLES)),
) -> dict:
    order = PurchaseOrderService(db).submit(po_id)
    return success(PurchaseOrderDetailOut.model_validate(order).model_dump(), message="采购单已提交")


@router.post("/purchase-orders/{po_id}/cancel", summary="取消采购单")
def cancel_purchase_order(
    po_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*BUYER_ROLES)),
) -> dict:
    order = PurchaseOrderService(db).cancel(po_id)
    return success(PurchaseOrderDetailOut.model_validate(order).model_dump(), message="采购单已取消")


# ---------------------------------------------------------------------------
# 到货登记
# ---------------------------------------------------------------------------
@router.get("/arrivals", summary="到货单分页列表")
def list_arrivals(
    query: PageQuery = Depends(),
    status: str | None = Query(None, pattern="^(PENDING|INSPECTED|CANCELLED)$", description="到货状态"),
    po_id: int | None = Query(None, ge=1, description="按采购单筛选"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    rows, total, page, page_size = ArrivalService(db).list_page(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        status=status,
        po_id=po_id,
    )
    items = [ArrivalOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))


@router.post("/arrivals", summary="登记到货")
def create_arrival(
    payload: ArrivalCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*RECEIVER_ROLES)),
) -> dict:
    arrival = ArrivalService(db).create(payload, user.id)
    return success(ArrivalOut.model_validate(arrival).model_dump(), message="到货已登记")

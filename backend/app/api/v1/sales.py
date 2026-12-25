"""销售与出库接口。

三个动作的语义差别，前端交互必须分开：

- `POST /sales-orders`：建**草稿**（NEW），只校验批次可售，不占量；
- `POST /sales-orders/{id}/submit`：**提交**（ALLOCATED），逐批次校验可分配量并占量；
- `POST /sales-orders/{id}/deliver`：**一站式出库**（建单 + 确认），扣库存、写流水、生成应收。

另外两个读接口是给下单页服务的：
- `GET /sales-orders/candidates?drug_id=`：FEFO 候选批次 + 临期提示；
- `GET /deliveries`：出库记录，仓管核对发货明细用。

**为什么候选挂在 /sales-orders/candidates 而不是 /{id}/candidates？**
设计文档原本写的是后者，但 DDL 要求销售明细**下单当刻**就指定批次
（追溯的硬要求），所以选批次发生在"订单还不存在"的时候。
候选只能按药品查——这是数据模型决定的，不是随意改动。

权限：销售单是销售员（SALES）的活，出库是仓管（WAREHOUSE）的活；
其余角色可查看（采购要了解销售动销、质检要追溯去向）。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.core.response import page_data, success
from app.models.user import User
from app.schemas.common import PageQuery
from app.schemas.sales import (
    CandidateOut,
    DeliverPayload,
    DeliveryCreate,
    DeliveryDetailOut,
    DeliveryOut,
    DeliveryStatus,
    SalesOrderCreate,
    SalesOrderDetailOut,
    SalesOrderOut,
    SalesStatus,
)
from app.services.delivery import DeliveryService
from app.services.sales import SalesOrderService

router = APIRouter(tags=["销售与出库"])

READ_ROLES = ("ADMIN", "PURCHASER", "WAREHOUSE", "SALES", "QA")
SALES_ROLES = ("ADMIN", "SALES")
WAREHOUSE_ROLES = ("ADMIN", "WAREHOUSE")


# ---------------------------------------------------------------------------
# 销售订单
# ---------------------------------------------------------------------------
@router.get("/sales-orders", summary="销售单分页列表")
def list_sales_orders(
    query: PageQuery = Depends(),
    status: SalesStatus | None = Query(None, description="按单据状态筛选"),
    customer_id: int | None = Query(None, ge=1, description="按客户筛选"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    rows, total, page, page_size = SalesOrderService(db).list_page(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        status=status,
        customer_id=customer_id,
    )
    # 列表用轻量出参（不含明细），避免 20 条单各自再查一次明细
    items = [SalesOrderOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))


@router.get("/sales-orders/candidates", summary="FEFO 候选批次（含临期提示）")
def list_candidates(
    drug_id: int = Query(..., ge=1, description="药品 id"),
    query: PageQuery = Depends(),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*SALES_ROLES)),
) -> dict:
    """注意：这个路由必须声明在 `/sales-orders/{so_id}` **之前**。

    FastAPI 按声明顺序匹配，若先声明 `/{so_id}`，"candidates" 会被当成
    so_id 去做 int 转换，直接 422。
    """
    rows, total, page, page_size = SalesOrderService(db).candidates(
        drug_id, page=query.page, page_size=query.page_size
    )
    items = [CandidateOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))


@router.get("/sales-orders/{so_id}", summary="销售单详情（含明细）")
def get_sales_order(
    so_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    order = SalesOrderService(db).get_detail(so_id)
    return success(SalesOrderDetailOut.model_validate(order).model_dump())


@router.post("/sales-orders", summary="新建销售单（草稿）")
def create_sales_order(
    payload: SalesOrderCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*SALES_ROLES)),
) -> dict:
    # 制单人取当前登录用户，绝不接受前端传 created_by
    order = SalesOrderService(db).create(payload, user.id)
    return success(
        SalesOrderDetailOut.model_validate(order).model_dump(), message="销售单已创建"
    )


@router.post("/sales-orders/{so_id}/submit", summary="提交销售单（校验并占量）")
def submit_sales_order(
    so_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*SALES_ROLES)),
) -> dict:
    order = SalesOrderService(db).submit(so_id)
    return success(
        SalesOrderDetailOut.model_validate(order).model_dump(), message="销售单已提交"
    )


@router.post("/sales-orders/{so_id}/cancel", summary="取消销售单")
def cancel_sales_order(
    so_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*SALES_ROLES)),
) -> dict:
    order = SalesOrderService(db).cancel(so_id)
    return success(
        SalesOrderDetailOut.model_validate(order).model_dump(), message="销售单已取消"
    )


@router.post("/sales-orders/{so_id}/deliver", summary="一站式发货（建单 + 确认）")
def deliver_sales_order(
    so_id: int,
    payload: DeliverPayload,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WAREHOUSE_ROLES)),
) -> dict:
    delivery = DeliveryService(db).deliver_now(so_id, payload, user.id)
    return success(
        DeliveryDetailOut.model_validate(delivery).model_dump(), message="出库已确认"
    )


# ---------------------------------------------------------------------------
# 出库单
# ---------------------------------------------------------------------------
@router.get("/deliveries", summary="出库单分页列表")
def list_deliveries(
    query: PageQuery = Depends(),
    status: DeliveryStatus | None = Query(None, description="按出库状态筛选"),
    so_id: int | None = Query(None, ge=1, description="按销售单筛选"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    rows, total, page, page_size = DeliveryService(db).list_page(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        status=status,
        so_id=so_id,
    )
    items = [DeliveryOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))


@router.get("/deliveries/{delivery_id}", summary="出库单详情（含明细）")
def get_delivery(
    delivery_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    delivery = DeliveryService(db).get_detail(delivery_id)
    return success(DeliveryDetailOut.model_validate(delivery).model_dump())


@router.post("/deliveries", summary="建出库草稿（不动库存）")
def create_delivery(
    payload: DeliveryCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WAREHOUSE_ROLES)),
) -> dict:
    delivery = DeliveryService(db).create(payload, user.id)
    return success(
        DeliveryDetailOut.model_validate(delivery).model_dump(),
        message="出库单已创建（草稿）",
    )


@router.post("/deliveries/{delivery_id}/confirm", summary="确认出库（扣库存 + 生成应收）")
def confirm_delivery(
    delivery_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WAREHOUSE_ROLES)),
) -> dict:
    delivery = DeliveryService(db).confirm(delivery_id, user.id)
    return success(
        DeliveryDetailOut.model_validate(delivery).model_dump(), message="出库已确认"
    )

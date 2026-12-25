"""应收与收款接口。

两个写入口的分工：
- 应收由出库自动生成（P4，见 services/delivery.py），本文件**不提供**"新建应收"；
- 收款是这里唯一的写操作：`POST /receivables/{id}/receipts`。

权限：应收涉及金额，只给管理员与销售（无独立财务角色）；
其余角色即使能看销售单，也看不到账务信息——"能看业务"不等于"能看钱"。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.core.response import page_data, success
from app.models.user import User
from app.schemas.common import PageQuery
from app.schemas.finance import (
    ReceiptIn,
    ReceiptOut,
    ReceivableOut,
    ReceivableStatus,
)
from app.services.finance import ReceivableService

router = APIRouter(tags=["应收与收款"])

FINANCE_ROLES = ("ADMIN", "SALES")


@router.get("/receivables", summary="应收分页列表")
def list_receivables(
    query: PageQuery = Depends(),
    status: ReceivableStatus | None = Query(None, description="按结算状态筛选"),
    customer_id: int | None = Query(None, ge=1, description="按客户筛选"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*FINANCE_ROLES)),
) -> dict:
    rows, total, page, page_size = ReceivableService(db).list_page(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        status=status,
        customer_id=customer_id,
    )
    items = [ReceivableOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))


@router.get("/receivables/{receivable_id}", summary="应收详情")
def get_receivable(
    receivable_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*FINANCE_ROLES)),
) -> dict:
    receivable = ReceivableService(db).get_detail(receivable_id)
    return success(ReceivableOut.model_validate(receivable).model_dump())


@router.get("/receivables/{receivable_id}/receipts", summary="某条应收的收款记录")
def list_receipts(
    receivable_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*FINANCE_ROLES)),
) -> dict:
    receipts = ReceivableService(db).list_receipts(receivable_id)
    return success([ReceiptOut.model_validate(row).model_dump() for row in receipts])


@router.post("/receivables/{receivable_id}/receipts", summary="登记收款")
def create_receipt(
    receivable_id: int,
    payload: ReceiptIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*FINANCE_ROLES)),
) -> dict:
    """收款成功后同时返回收款单与更新后的应收头，前端一次刷新两个区域。"""
    receipt, receivable = ReceivableService(db).receive(receivable_id, payload, user.id)
    return success(
        {
            "receipt": ReceiptOut.model_validate(receipt).model_dump(),
            "receivable": ReceivableOut.model_validate(receivable).model_dump(),
        },
        message="收款已登记",
    )

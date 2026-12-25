"""召回接口：发起 → 通知 → 退回 → 处置 → 关闭（另含取消）。

权限按"谁对哪一步负责"划分：

- 发起/通知/处置/关闭：质量管理员（ADMIN / QA）——召回是质量决策；
- 登记退回：仓库（ADMIN / WAREHOUSE）——货是退到仓库的，数量由仓管点收；
- 取消：同样给质量管理员，且只在通知客户之前允许。

`POST /recalls/{id}/notify` 会**同时**生成通知单：前端不需要先查"卖给了谁"，
服务端沿已确认出库单反查客户。这也是"已售追溯"落到接口上的样子。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.core.response import page_data, success
from app.models.user import User
from app.schemas.common import PageQuery
from app.schemas.recall import (
    RecallCreate,
    RecallDetailOut,
    RecallDisposeIn,
    RecallOut,
    RecallReturnIn,
    RecallStatus,
)
from app.services.recall import RecallService

router = APIRouter(tags=["召回"])

READ_ROLES = ("ADMIN", "PURCHASER", "WAREHOUSE", "SALES", "QA")
QC_ROLES = ("ADMIN", "QA")
WAREHOUSE_ROLES = ("ADMIN", "WAREHOUSE")


@router.get("/recalls", summary="召回单分页列表")
def list_recalls(
    query: PageQuery = Depends(),
    status: RecallStatus | None = Query(None, description="按召回状态筛选"),
    batch_id: int | None = Query(None, ge=1, description="按批次筛选"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    rows, total, page, page_size = RecallService(db).list_page(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        status=status,
        batch_id=batch_id,
    )
    items = [RecallOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))


@router.get("/recalls/{recall_id}", summary="召回详情（含各客户通知单）")
def get_recall(
    recall_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    recall = RecallService(db).get_detail(recall_id)
    return success(RecallDetailOut.model_validate(recall).model_dump())


@router.post("/recalls", summary="发起召回（立即冻结该批次可售库存）")
def create_recall(
    payload: RecallCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*QC_ROLES)),
) -> dict:
    recall = RecallService(db).create(payload, user.id)
    return success(
        RecallDetailOut.model_validate(recall).model_dump(),
        message="召回已发起，该批次已全局冻结",
    )


@router.post("/recalls/{recall_id}/notify", summary="按已售记录通知客户")
def notify_recall(
    recall_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*QC_ROLES)),
) -> dict:
    recall = RecallService(db).notify(recall_id)
    return success(
        RecallDetailOut.model_validate(recall).model_dump(),
        message=f"已生成 {len(recall.notices)} 条客户通知",
    )


@router.post("/recalls/{recall_id}/returns", summary="登记客户退回（入隔离区冻结）")
def register_recall_return(
    recall_id: int,
    payload: RecallReturnIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WAREHOUSE_ROLES)),
) -> dict:
    recall = RecallService(db).register_return(recall_id, payload, user.id)
    return success(
        RecallDetailOut.model_validate(recall).model_dump(), message="退回已登记"
    )


@router.post("/recalls/{recall_id}/dispose", summary="处置退回的货")
def dispose_recall(
    recall_id: int,
    payload: RecallDisposeIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*QC_ROLES)),
) -> dict:
    recall = RecallService(db).dispose(recall_id, payload, user.id)
    return success(
        RecallDetailOut.model_validate(recall).model_dump(), message="处置已登记"
    )


@router.post("/recalls/{recall_id}/close", summary="关闭召回（要求退回量已全部处置）")
def close_recall(
    recall_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*QC_ROLES)),
) -> dict:
    recall = RecallService(db).close(recall_id)
    return success(
        RecallDetailOut.model_validate(recall).model_dump(), message="召回已关闭"
    )


@router.post("/recalls/{recall_id}/cancel", summary="取消召回（仅限未通知）")
def cancel_recall(
    recall_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*QC_ROLES)),
) -> dict:
    recall = RecallService(db).cancel(recall_id)
    return success(
        RecallDetailOut.model_validate(recall).model_dump(), message="召回已取消"
    )

"""库存查询接口：台账 + 流水（只读）。

这里**没有**"直接改库存"的接口，这是刻意的：
库存余额只能由入库、出库、退货、召回这些业务动作在各自的事务里改，
并且每次改动都必须同时写一条流水。开一个"改数量"的口子，
等于允许账和流水脱节，对账就永远做不平了。

两个接口返回的是两类不同东西：
- `/inventory/batches`：库存台账（余额 + 药品名/批号/仓库/库位 + 距效期天数）；
  它是 JOIN 出来的**读模型**，字段为展示服务，不对应任何一张表。
- `/inventory/ledger`：库存流水（只追加的凭证），字段与表一一对应，
  对账时用它按时间顺序累加，和余额行相互印证。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.core.response import page_data, success
from app.models.user import User
from app.schemas.common import PageQuery
from app.schemas.inventory import BatchStockOut, LedgerBizType, StockLedgerOut
from app.services.inventory import InventoryService

router = APIRouter(tags=["库存"])

# 库存是所有岗位的共同语言：销售要判断能不能发、质检要查隔离量、采购要查到货结果
READ_ROLES = ("ADMIN", "PURCHASER", "WAREHOUSE", "SALES", "QA")


@router.get("/inventory/batches", summary="库存台账（按批次 × 库位）")
def list_stock(
    query: PageQuery = Depends(),
    drug_id: int | None = Query(None, ge=1, description="按药品筛选"),
    warehouse_id: int | None = Query(None, ge=1, description="按仓库筛选"),
    batch_id: int | None = Query(None, ge=1, description="按批次筛选"),
    exclude_empty: bool = Query(True, description="是否隐藏已发完的 0 库存行"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    rows, total, page, page_size = InventoryService(db).list_stock(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        drug_id=drug_id,
        warehouse_id=warehouse_id,
        batch_id=batch_id,
        exclude_empty=exclude_empty,
    )
    # 台账是多列读模型：Row → dict 再交给 Pydantic，避免把 Row 内部结构暴露出去
    items = [
        BatchStockOut.model_validate(dict(row._mapping)).model_dump() for row in rows
    ]
    return success(page_data(items, total, page, page_size))


@router.get("/inventory/ledger", summary="库存流水分页列表")
def list_ledger(
    query: PageQuery = Depends(),
    batch_id: int | None = Query(None, ge=1, description="按批次筛选"),
    location_id: int | None = Query(None, ge=1, description="按库位筛选"),
    biz_type: LedgerBizType | None = Query(None, description="按业务类型筛选"),
    biz_no: str | None = Query(None, max_length=32, description="按来源单据号精确匹配"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    rows, total, page, page_size = InventoryService(db).list_ledger(
        page=query.page,
        page_size=query.page_size,
        keyword=query.keyword,
        batch_id=batch_id,
        location_id=location_id,
        biz_type=biz_type,
        biz_no=biz_no,
    )
    items = [StockLedgerOut.model_validate(row).model_dump() for row in rows]
    return success(page_data(items, total, page, page_size))

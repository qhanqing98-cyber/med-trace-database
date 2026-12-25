"""库存查询服务：只读。

库存这一层没有"写"的入口——余额只能由入库、出库、退货、召回这些
业务动作在各自的事务里改，任何"直接改库存"的接口都是给对账埋雷。
所以这个服务只有两个方法：看台账（带药品/仓库/效期）和看流水。

两个查询的分页方法不同，原因很实在：
- 台账是多列 JOIN 的读模型 → 用 paginate_rows（db.execute 取整行）；
- 流水是整行实体 → 用 paginate（db.scalars 取第一列实体）。
传错会得到一堆 int，仓储层已把两个方法分开命名，这里按类型选对的。
"""

from sqlalchemy.orm import Session

from app.models.inventory import StockLedger
from app.repositories.base import DEFAULT_PAGE_SIZE
from app.repositories.inventory import InventoryRepository, StockLedgerRepository


class InventoryService:
    def __init__(self, db: Session) -> None:
        self.repo = InventoryRepository(db)
        self.ledger_repo = StockLedgerRepository(db)

    def list_stock(
        self,
        *,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        keyword: str | None = None,
        drug_id: int | None = None,
        warehouse_id: int | None = None,
        batch_id: int | None = None,
        exclude_empty: bool = True,
    ):
        """库存台账：按效期升序，临期/过期批次排最前。返回 (Row 列表, 总数, 页码, 每页条数)。"""
        stmt = self.repo.stock_stmt(
            keyword=keyword,
            drug_id=drug_id,
            warehouse_id=warehouse_id,
            batch_id=batch_id,
            exclude_empty=exclude_empty,
        )
        return self.repo.paginate_rows(stmt, page, page_size)

    def list_ledger(
        self,
        *,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        keyword: str | None = None,
        batch_id: int | None = None,
        location_id: int | None = None,
        biz_type: str | None = None,
        biz_no: str | None = None,
    ):
        """库存流水：按来源单据、批次、库位、业务类型筛选。"""
        filters = []
        if batch_id is not None:
            filters.append(StockLedger.batch_id == batch_id)
        if location_id is not None:
            filters.append(StockLedger.location_id == location_id)
        if biz_type is not None:
            filters.append(StockLedger.biz_type == biz_type)
        if biz_no is not None:
            filters.append(StockLedger.biz_no == biz_no)

        stmt = self.ledger_repo.list_stmt(keyword=keyword, extra_filters=filters)
        return self.ledger_repo.paginate(stmt, page, page_size)

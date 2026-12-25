"""repositories：纯数据访问层。

只做三件事：拼查询、取/写数据、分页。**不做业务判断**（比如"库存够不够"
"状态能不能撤销"属于 service 层）。这条界线让查询可以被复用，
也让业务规则集中在一处、便于答辩时讲清楚。
"""

from app.repositories.base import BaseRepository, prefix_pattern
from app.repositories.batch import BatchRepository
from app.repositories.inbound import ArrivalRepository, InboundRepository
from app.repositories.inventory import InventoryRepository, StockLedgerRepository
from app.repositories.masterdata import (
    CustomerRepository,
    DrugRepository,
    LocationRepository,
    SupplierRepository,
    WarehouseRepository,
)
from app.repositories.purchase import PurchaseOrderItemRepository, PurchaseOrderRepository
from app.repositories.user import UserRepository

__all__ = [
    "BaseRepository",
    "prefix_pattern",
    "SupplierRepository",
    "CustomerRepository",
    "DrugRepository",
    "WarehouseRepository",
    "LocationRepository",
    "UserRepository",
    "BatchRepository",
    "PurchaseOrderRepository",
    "PurchaseOrderItemRepository",
    "ArrivalRepository",
    "InboundRepository",
    "InventoryRepository",
    "StockLedgerRepository",
]

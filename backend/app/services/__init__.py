"""services：业务规则与事务边界。

三条硬规定（AGENT.md 第 4 条）：
1. 一个业务动作 = 一个事务，用 `with transaction(db)` 包住"校验 → 变更 → 写流水"。
2. 这里不写 SQL，只调 repository；也不碰 HTTP，不认识 Request/Response。
3. 单据状态只能由状态机方法推动，禁止在别处直接赋值。
"""

from app.services.auth import AuthService
from app.services.inbound import ArrivalService, InboundService
from app.services.inventory import InventoryService
from app.services.masterdata import (
    CustomerService,
    DrugService,
    LocationService,
    SupplierService,
    WarehouseService,
)
from app.services.purchase import PurchaseOrderService

__all__ = [
    "AuthService",
    "SupplierService",
    "CustomerService",
    "DrugService",
    "WarehouseService",
    "LocationService",
    "PurchaseOrderService",
    "ArrivalService",
    "InboundService",
    "InventoryService",
]

"""schemas：接口的出入参定义。

为什么不让 ORM 对象直接进出接口？
1. 安全：User 对象带 password_hash，直接返回等于把散列泄露给浏览器。
   出参模型只声明该露的字段，多一个都出不去。
2. 稳定：数据库加个内部列，只要不进 schema，接口契约就不变。
3. 文档：Pydantic 模型会自动变成 OpenAPI 里的字段说明，前端照着写。
"""

from app.schemas.auth import LoginRequest, LoginResult, UserOut
from app.schemas.common import OutModel, PageQuery, StatusIn, StrictModel
from app.schemas.inbound import (
    ArrivalCreate,
    ArrivalOut,
    InboundCreate,
    InboundDetailOut,
    InboundItemIn,
    InboundItemOut,
    InboundOut,
)
from app.schemas.inventory import (
    BatchStockOut,
    InventoryOut,
    StockLedgerOut,
    StockLedgerQuery,
)
from app.schemas.masterdata import (
    CustomerCreate,
    CustomerOut,
    CustomerUpdate,
    DrugCreate,
    DrugDetailOut,
    DrugOut,
    DrugPackIn,
    DrugPackOut,
    DrugUpdate,
    LocationCreate,
    LocationOut,
    LocationUpdate,
    SupplierCreate,
    SupplierOut,
    SupplierUpdate,
    WarehouseCreate,
    WarehouseOut,
    WarehouseUpdate,
)
from app.schemas.purchase import (
    PurchaseItemIn,
    PurchaseItemOut,
    PurchaseOrderCreate,
    PurchaseOrderDetailOut,
    PurchaseOrderOut,
)

__all__ = [
    "LoginRequest",
    "LoginResult",
    "UserOut",
    "PageQuery",
    "StatusIn",
    "StrictModel",
    "OutModel",
    "SupplierCreate",
    "SupplierUpdate",
    "SupplierOut",
    "CustomerCreate",
    "CustomerUpdate",
    "CustomerOut",
    "DrugCreate",
    "DrugUpdate",
    "DrugOut",
    "DrugDetailOut",
    "DrugPackIn",
    "DrugPackOut",
    "WarehouseCreate",
    "WarehouseUpdate",
    "WarehouseOut",
    "LocationCreate",
    "LocationUpdate",
    "LocationOut",
    "PurchaseItemIn",
    "PurchaseOrderCreate",
    "PurchaseItemOut",
    "PurchaseOrderOut",
    "PurchaseOrderDetailOut",
    "ArrivalCreate",
    "ArrivalOut",
    "InboundItemIn",
    "InboundCreate",
    "InboundItemOut",
    "InboundOut",
    "InboundDetailOut",
    "InventoryOut",
    "BatchStockOut",
    "StockLedgerOut",
    "StockLedgerQuery",
]

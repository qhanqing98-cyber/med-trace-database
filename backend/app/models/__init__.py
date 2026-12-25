"""models：SQLAlchemy ORM 映射。每张表一个类，字段与 db/ 下手写 DDL 一一对应。

一条铁律：**表结构的事实来源是 db/*.sql，不是这里的类**。
所以本层只做映射（读表），从不调用 `Base.metadata.create_all()`，
否则会绕过手写 DDL 里的 CHECK 约束、注释与索引，出现"代码建的表"和
"脚本建的表"两份不一致的结构。
"""

from app.models.base import Base, CreatedAtMixin, TimestampMixin
from app.models.batch import Batch
from app.models.finance import Receipt, Receivable
from app.models.inbound import Arrival, Inbound, InboundItem
from app.models.inventory import Inventory, StockLedger
from app.models.masterdata import Customer, Drug, DrugPack, Location, Supplier, Warehouse
from app.models.purchase import PurchaseOrder, PurchaseOrderItem
from app.models.recall import Recall, RecallNotice
from app.models.returns import SalesReturn
from app.models.sales import Delivery, DeliveryItem, SalesOrder, SalesOrderItem
from app.models.user import User

# 显式列出（而不是自动扫描）是为了让 `from app.models import User` 这类导入
# 一定触发模块加载——SQLAlchemy 只有"类被 import 过"才知道这张表存在。
__all__ = [
    "Base",
    "CreatedAtMixin",
    "TimestampMixin",
    "User",
    "Supplier",
    "Customer",
    "Drug",
    "DrugPack",
    "Warehouse",
    "Location",
    "Batch",
    "PurchaseOrder",
    "PurchaseOrderItem",
    "Arrival",
    "Inbound",
    "InboundItem",
    "Inventory",
    "StockLedger",
    "SalesOrder",
    "SalesOrderItem",
    "Delivery",
    "DeliveryItem",
    "Receivable",
    "Receipt",
    "SalesReturn",
    "Recall",
    "RecallNotice",
]

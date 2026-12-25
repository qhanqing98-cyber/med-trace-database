"""repositories：纯数据访问层。

只做三件事：拼查询、取/写数据、分页。**不做业务判断**（比如"库存够不够"
"状态能不能撤销"属于 service 层）。这条界线让查询可以被复用，
也让业务规则集中在一处、便于答辩时讲清楚。
"""

from app.repositories.base import BaseRepository
from app.repositories.masterdata import (
    CustomerRepository,
    DrugRepository,
    LocationRepository,
    SupplierRepository,
    WarehouseRepository,
)

__all__ = [
    "BaseRepository",
    "SupplierRepository",
    "CustomerRepository",
    "DrugRepository",
    "WarehouseRepository",
    "LocationRepository",
]

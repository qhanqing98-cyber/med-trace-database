"""库存与库存流水的出入参，对照 db/06_inventory.sql。

两种出参刻意分开，因为它们回答的是两个不同问题：

- `InventoryOut`：一行原始余额（批次 × 库位，可售/冻结/账面）。
  接口 `GET /inventory/available?drug_id=` 用的就是它，给 FEFO 选批次用，
  字段最少、最贴近表结构。

- `BatchStockOut`：给"库存台账"页面看的展示行。
  用户要看的是"阿莫西林 / 批号 AMX20250615 / 25 天后到期 / A-01 库位 /
  可售 150 盒"，而不是一堆 id。所以这一行是 JOIN 药品、批次、仓库、库位
  之后组装出来的——**读模型**，不对应任何一张表，也不允许反向写入。

流水出参与表一一对应：它是"只追加"的凭证，字段名保持原样（biz_type、
direction、balance_after），前端按业务类型上色即可。
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import OutModel

# 与 DDL 的 CHECK 约束一致：流水方向与业务类型都是有限集合
LedgerDirection = Literal[1, -1, 0]
LedgerBizType = Literal[
    "PURCHASE_IN",
    "SALE_OUT",
    "SALE_RETURN_IN",
    "RETURN_RELEASE",
    "RETURN_ISOLATE",
    "RECALL_FREEZE",
    "RECALL_RETURN_IN",
    "RECALL_DISPOSE",
    "ADJUST",
    "EXPIRE",
]


class InventoryOut(OutModel):
    """库存余额原始行（批次 × 库位）。"""

    id: int
    batch_id: int
    location_id: int
    qty_on_hand: Decimal
    qty_available: Decimal
    qty_frozen: Decimal
    updated_at: datetime


class BatchStockOut(BaseModel):
    """库存台账展示行：库存余额 + 药品/批次/仓库/库位的名称。

    为什么 days_to_expiry 由服务端算？前端拿 expiry_date 与浏览器时间相减，
    用户改一下系统时间就能把临期批次"变"成不临期；有效期是合规判断，
    时间基准必须在服务端。
    """

    batch_id: int
    drug_id: int
    drug_code: str
    drug_name: str
    spec: str
    batch_no: str
    production_date: date
    expiry_date: date
    batch_status: str
    warehouse_id: int
    warehouse_name: str
    location_id: int
    location_code: str
    qty_on_hand: Decimal
    qty_available: Decimal
    qty_frozen: Decimal
    # 距有效期天数：负数表示已过期（当天 = 0，仍按业务口径可售）
    days_to_expiry: int


class StockLedgerOut(OutModel):
    """库存流水行（只追加，不允许修改/删除）。"""

    id: int
    ledger_no: str
    biz_type: str
    biz_no: str
    biz_item_id: int | None
    batch_id: int
    location_id: int
    direction: LedgerDirection
    change_qty: Decimal
    balance_after: Decimal
    unit_cost: Decimal
    operator_id: int | None
    idem_key: str
    remark: str | None
    created_at: datetime


class StockLedgerQuery(BaseModel):
    """流水查询的筛选条件（不含分页，分页复用 PageQuery）。

    单独一个模型而不是直接写 6 个 Query 参数：流水是审计数据，
    以后还会按"业务单号、操作人、时间段"组合筛选，把条件收在一处更好维护。
    """

    batch_id: int | None = Field(None, ge=1, description="按批次筛选")
    location_id: int | None = Field(None, ge=1, description="按库位筛选")
    biz_type: LedgerBizType | None = Field(None, description="按业务类型筛选")
    biz_no: str | None = Field(None, max_length=32, description="按来源单据号精确匹配")

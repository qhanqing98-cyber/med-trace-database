"""到货与验收入库的出入参，对照 db/05_inbound.sql。

链路是三级：采购单 → 到货登记（可多次）→ 验收入库单（按批次 × 库位）。
所以这里的入参也按"谁在什么时候提交什么"来设计：

- 到货：仓管只需要说"哪张采购单、什么时候到的"。
  到货行（本次每样来了多少）在 T05 的 DDL 里没有对应表，
  数量统一在入库明细上体现——这样"到货登记"和"数量记账"不会出现两个真相。

- 入库：每行必须落到"核销哪条采购明细 + 哪个批次 + 哪个库位 + 多少"。
  批次有两种给法，二选一（见 InboundItemIn 的校验）：
  1. 已有批次：直接给 batch_id（同批号再次入库、退回复检等场景）；
  2. 新批次：给 batch_no + 生产日期 + 有效期，服务层按 (drug_id, batch_no) 查，
     不存在才建——这样"同批号重复录入"不会在批次表里留两条。
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.common import OutModel, StrictModel

# 与 DDL 的 CHECK 约束一致
ArrivalStatus = Literal["PENDING", "INSPECTED", "CANCELLED"]
InboundStatus = Literal["DRAFT", "CONFIRMED", "CANCELLED"]
QcResult = Literal["PASS", "FAIL"]


# ===========================================================================
# 到货登记
# ===========================================================================
class ArrivalCreate(StrictModel):
    po_id: int = Field(..., ge=1, description="关联采购单")
    # 允许为空：补录历史单据要能填过去的日期；不传取服务器当前时间
    arrived_at: datetime | None = Field(None, description="到货时间，不传取当前时间")
    remark: str | None = Field(None, max_length=255)


class ArrivalOut(OutModel):
    # arrival 表没有 created_at（见 05_inbound.sql），出参也不能有
    id: int
    arrival_no: str
    po_id: int
    arrived_at: datetime
    status: str
    created_by: int
    remark: str | None


# ===========================================================================
# 验收入库
# ===========================================================================
class InboundItemIn(StrictModel):
    """入库明细行：一个批次 × 一个库位 × 一个数量。"""

    po_item_id: int = Field(..., ge=1, description="核销哪条采购明细")
    location_id: int = Field(..., ge=1, description="入哪个库位（必须属于单头的仓库）")
    qty: Decimal = Field(
        ...,
        gt=0,
        max_digits=14,
        decimal_places=3,
        description="入库数量（基本单位；包装换算在下单时已折算）",
    )
    qc_result: QcResult = Field("PASS", description="PASS 入可售池 / FAIL 直接进冻结")

    # ---- 批次：二选一 ----
    batch_id: int | None = Field(None, ge=1, description="已有批次 id；新批次不传")
    batch_no: str | None = Field(None, max_length=64, description="生产批号（新批次时必传）")
    production_date: date | None = Field(None, description="生产日期（新批次时必传）")
    expiry_date: date | None = Field(None, description="有效期至（新批次时必传，须晚于生产日期）")

    remark: str | None = Field(None, max_length=255)

    @model_validator(mode="after")
    def _check_batch_source(self) -> "InboundItemIn":
        """批次二选一，且不能混用。

        为什么不允许"给了 batch_id 又给批号"？因为批号是无法互相校验的：
        两者不一致时，到底以哪个为准？与其猜，不如让调用方明确一种来源。
        """
        has_new = bool(self.batch_no or self.production_date or self.expiry_date)
        if self.batch_id is not None:
            if has_new:
                raise ValueError("batch_id 与 batch_no/生产日期/有效期不能同时提供")
            return self

        missing = [
            name
            for name, value in (
                ("batch_no", self.batch_no),
                ("production_date", self.production_date),
                ("expiry_date", self.expiry_date),
            )
            if value is None
        ]
        if missing:
            raise ValueError(
                "新批次必须同时提供 batch_no / production_date / expiry_date，缺少：" + "、".join(missing)
            )

        # 与 DDL 的 CHECK (expiry_date > production_date) 保持同一口径，
        # 提前在入参层拦住，用户看到的提示比 3819 触发的英文报错清楚
        if self.expiry_date <= self.production_date:  # type: ignore[operator]
            raise ValueError("有效期必须晚于生产日期")
        return self


class InboundCreate(StrictModel):
    """新建验收入库单（DRAFT）：确认之前不动任何库存。"""

    arrival_id: int = Field(..., ge=1, description="关联到货单")
    warehouse_id: int = Field(..., ge=1, description="入库仓库；明细库位必须属于它")
    remark: str | None = Field(None, max_length=255)
    items: list[InboundItemIn] = Field(..., min_length=1, description="至少一行明细")


class InboundItemOut(OutModel):
    id: int
    inbound_id: int
    po_item_id: int
    batch_id: int
    location_id: int
    qty: Decimal
    unit_cost: Decimal
    qc_result: str
    remark: str | None


class InboundOut(OutModel):
    """列表用：不含明细。"""

    id: int
    inbound_no: str
    arrival_id: int
    warehouse_id: int
    status: str
    created_by: int
    confirmed_by: int | None
    confirmed_at: datetime | None
    remark: str | None


class InboundDetailOut(InboundOut):
    """详情用：带明细。调用方必须已用 selectinload(Inbound.items) 预取。"""

    items: list[InboundItemOut]

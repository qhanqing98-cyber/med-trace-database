"""到货登记与验收入库服务：P3 的核心一步。

业务链路（与 docs/design/04-system-design.md 第 5 节对应）：

    采购单 SUBMITTED/PARTIAL
        └─ 到货登记 PENDING          ← 货到门口，只登记，不动库存
             └─ 验收入库单 DRAFT      ← 逐行指定 采购明细 + 批次 + 库位 + 质检结论
                  └─ 确认 CONFIRMED   ← 这一刻才真正记账：
                                        库存余额 + 库存流水 + 累计到货量 + 单据状态

为什么"确认"必须是一个事务？
确认要做四件互相依赖的事：加库存余额、写库存流水、推进采购明细的累计到货量、
改三张单据的状态。任何一件失败都必须全部回滚——只加了余额没写流水，
账就永远对不平；只推进了累计量没加库存，采购单会显示"已到货"而仓库没货。

并发控制的三道闸门：
1. 入库单行锁：同一张单只能被确认一次（第二个人拿到锁时状态已是 CONFIRMED）；
2. 批次行锁：同一批次的入库串行化，避免两条并发请求各建一条 (批次, 库位) 库存行；
3. 累计到货量的条件更新：`WHERE 已到 + 本次 <= 采购量`，影响行数为 0 即超收。
   这是最后一道，也是最硬的一道——即使前两道被绕过，数量也越不过去。

可售还是冻结？
只有"质检合格 PASS"且"批次状态 NORMAL"的货才进可售池；其余全部进冻结。
批次一旦有不合格的行，整批转为 QUARANTINE——已入库的那部分可售量不搬动，
靠 P4 的可售判定（批次状态）拦住，避免"改状态时批量搬库存"的重逻辑。
"""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.exceptions import BizError
from app.core.numbering import ARRIVAL as AR_PREFIX
from app.core.numbering import INBOUND as IN_PREFIX
from app.core.numbering import STOCK_LEDGER as LG_PREFIX
from app.core.numbering import next_doc_no
from app.core.response import BizCode
from app.models.batch import Batch
from app.models.inbound import Arrival, Inbound, InboundItem
from app.models.inventory import StockLedger
from app.models.purchase import PurchaseOrder, PurchaseOrderItem
from app.repositories.base import DEFAULT_PAGE_SIZE
from app.repositories.batch import BatchRepository
from app.repositories.inbound import ArrivalRepository, InboundRepository
from app.repositories.inventory import InventoryRepository
from app.repositories.masterdata import LocationRepository, WarehouseRepository
from app.repositories.purchase import PurchaseOrderItemRepository, PurchaseOrderRepository
from app.schemas.inbound import ArrivalCreate, InboundCreate, InboundItemIn
from app.services.state import ARRIVAL, INBOUND, PURCHASE_ORDER, ensure_transition

# 化验入库在库存流水里对应的业务类型（DDL 的 ck_ledger_type 允许值之一）
_BIZ_PURCHASE_IN = "PURCHASE_IN"


def _local_naive(value: datetime | None) -> datetime:
    """把入参时间统一成"本地时间 + 无时区"。

    MySQL 的 DATETIME 不存时区。前端可能传 "2026-12-25T02:00:00Z"（UTC），
    直接把带时区的 datetime 交给驱动会拼出 "+00:00" 后缀，MySQL 直接报 1292。
    所以边界上统一转换：带时区的先转本地再去掉 tzinfo；不带时区的原样使用。
    """
    if value is None:
        return datetime.now()
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value


class ArrivalService:
    """到货登记：只登记，不动库存。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = ArrivalRepository(db)
        self.po_repo = PurchaseOrderRepository(db)

    def list_page(
        self,
        *,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        keyword: str | None = None,
        status: str | None = None,
        po_id: int | None = None,
    ):
        filters = []
        if po_id is not None:
            filters.append(Arrival.po_id == po_id)
        stmt = self.repo.list_stmt(keyword=keyword, status=status, extra_filters=filters)
        return self.repo.paginate(stmt, page, page_size)

    def create(self, payload: ArrivalCreate, operator_id: int) -> Arrival:
        """登记一次到货。

        只有"已提交/部分到货"的采购单才能到货：
        草稿单还没被审批，取消/关闭的单不该再有货进来。
        """
        with transaction(self.db):
            po = self.po_repo.get_or_404(payload.po_id, "采购单")
            if po.status not in ("SUBMITTED", "PARTIAL"):
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"采购单当前状态 {po.status}，不能登记到货（需 SUBMITTED / PARTIAL）",
                )

            arrival = Arrival(
                arrival_no=next_doc_no(self.db, AR_PREFIX),
                po_id=po.id,
                arrived_at=_local_naive(payload.arrived_at),
                status="PENDING",
                created_by=operator_id,
                remark=payload.remark,
            )
            self.db.add(arrival)

        # 事务已提交；对象在 expire_on_commit=False 下仍可用，直接返回给路由
        return arrival


class InboundService:
    """验收入库：草稿不动账，确认才记账。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = InboundRepository(db)
        self.arrival_repo = ArrivalRepository(db)
        self.po_repo = PurchaseOrderRepository(db)
        self.po_item_repo = PurchaseOrderItemRepository(db)
        self.batch_repo = BatchRepository(db)
        self.inv_repo = InventoryRepository(db)
        self.warehouse_repo = WarehouseRepository(db)
        self.location_repo = LocationRepository(db)

    # ------------------------------------------------------------------
    # 读
    # ------------------------------------------------------------------
    def list_page(
        self,
        *,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        keyword: str | None = None,
        status: str | None = None,
        arrival_id: int | None = None,
    ):
        filters = []
        if arrival_id is not None:
            filters.append(Inbound.arrival_id == arrival_id)
        stmt = self.repo.list_stmt(keyword=keyword, status=status, extra_filters=filters)
        return self.repo.paginate(stmt, page, page_size)

    def get_detail(self, inbound_id: int) -> Inbound:
        inbound = self.repo.get_detail(inbound_id)
        if inbound is None:
            raise BizError(BizCode.NOT_FOUND, f"入库单不存在：id={inbound_id}")
        return inbound

    # ------------------------------------------------------------------
    # 建单（DRAFT）
    # ------------------------------------------------------------------
    def create(self, payload: InboundCreate, operator_id: int) -> Inbound:
        """建验收入库草稿。

        草稿阶段要做的校验都是"这单说不说得通"：
        到货单还能验收吗、采购单还能到货吗、库位是否属于这个仓库、
        批次与药品对不对得上、本次数量有没有明显超过未到货量。

        注意累计量的最终闸门不在这里——草稿不动账，两个草稿可以都通过。
        真正的拦截在 confirm 的条件更新里（`arrived_qty + 本次 <= qty`）。
        """
        with transaction(self.db):
            arrival = self.arrival_repo.get_or_404(payload.arrival_id, "到货单")
            if arrival.status != "PENDING":
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"到货单当前状态 {arrival.status}，不能再验收入库",
                )

            po = self.po_repo.get_or_404(arrival.po_id, "采购单")
            if po.status not in ("SUBMITTED", "PARTIAL"):
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"采购单当前状态 {po.status}，不能继续到货（需 SUBMITTED / PARTIAL）",
                )

            warehouse = self.warehouse_repo.get_or_404(payload.warehouse_id, "仓库")
            if warehouse.status != 1:
                raise BizError(BizCode.STATE_NOT_ALLOWED, f"仓库「{warehouse.name}」已停用")

            # 一次取回全部采购明细：后面每行都要核销到其中一条
            po_items = {item.id: item for item in self.po_item_repo.list_by_po(po.id)}
            # 同一采购明细可能拆到多个库位，这里按行累计本次入库量
            want: defaultdict[int, Decimal] = defaultdict(lambda: Decimal("0.000"))

            items: list[InboundItem] = []
            for line in payload.items:
                po_item = po_items.get(line.po_item_id)
                if po_item is None:
                    raise BizError(
                        BizCode.PARAM_ERROR,
                        f"采购明细 {line.po_item_id} 不属于采购单 {po.order_no}",
                    )

                location = self.location_repo.get_or_404(line.location_id, "库位")
                if location.warehouse_id != warehouse.id:
                    raise BizError(
                        BizCode.PARAM_ERROR,
                        f"库位「{location.code}」不属于仓库「{warehouse.name}」",
                    )
                if location.status != 1:
                    raise BizError(BizCode.STATE_NOT_ALLOWED, f"库位「{location.code}」已停用")

                batch = self._resolve_batch(line, po_item, po)
                want[po_item.id] += line.qty

                # 提前提示（非最终闸门）：本单该行累计已超过"采购量 − 已到货量"
                remaining = po_item.qty - po_item.arrived_qty
                if want[po_item.id] > remaining:
                    raise BizError(
                        BizCode.QTY_OVERFLOW,
                        f"「{po_item.drug_name}」本次入库合计 {want[po_item.id]}，"
                        f"超过未到货量 {remaining}",
                    )

                items.append(
                    InboundItem(
                        po_item_id=po_item.id,
                        batch_id=batch.id,
                        location_id=location.id,
                        qty=line.qty,
                        # 成本取自采购明细快照：同一批货的成本在采购时就定好了
                        unit_cost=po_item.unit_cost,
                        qc_result=line.qc_result,
                        remark=line.remark,
                    )
                )

            inbound = Inbound(
                inbound_no=next_doc_no(self.db, IN_PREFIX),
                arrival_id=arrival.id,
                warehouse_id=warehouse.id,
                status="DRAFT",
                created_by=operator_id,
                remark=payload.remark,
                items=items,
            )
            self.db.add(inbound)

        return self.get_detail(inbound.id)

    # ------------------------------------------------------------------
    # 确认入库（真正记账）
    # ------------------------------------------------------------------
    def confirm(self, inbound_id: int, operator_id: int) -> Inbound:
        """确认入库：DRAFT → CONFIRMED，同时写库存余额、流水、累计到货量。

        锁的获取顺序固定为：入库单 → 到货单 → 采购单 → 批次 → 库存行 → 采购明细。
        所有写操作都按这个顺序加锁，两个并发确认就不会交叉等待（避免死锁）。
        """
        with transaction(self.db):
            inbound = self._lock(inbound_id)
            ensure_transition(INBOUND, inbound.status, "CONFIRMED")

            arrival = self.arrival_repo.get_for_update(inbound.arrival_id)
            if arrival is None:
                raise BizError(BizCode.NOT_FOUND, f"到货单不存在：id={inbound.arrival_id}")
            if arrival.status != "INSPECTED":
                # PENDING → INSPECTED 合法；CANCELLED → INSPECTED 会被 2002 拦下
                ensure_transition(ARRIVAL, arrival.status, "INSPECTED")

            po = self.po_repo.get_for_update(arrival.po_id)
            if po is None:
                raise BizError(BizCode.NOT_FOUND, f"采购单不存在：id={arrival.po_id}")
            if po.status not in ("SUBMITTED", "PARTIAL"):
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"采购单当前状态 {po.status}，不能再入库",
                )

            for item in inbound.items:
                self._apply_item(inbound, item, operator_id)

            # 采购单状态：还有没到货的 → PARTIAL；全部到齐 → RECEIVED
            # 用聚合 SQL 现算，避免读会话里可能已过期的明细对象
            remaining = self.po_item_repo.remaining_qty(po.id)
            target = "RECEIVED" if remaining == 0 else "PARTIAL"
            if po.status != target:
                ensure_transition(PURCHASE_ORDER, po.status, target)
                po.status = target

            inbound.status = "CONFIRMED"
            inbound.confirmed_by = operator_id
            inbound.confirmed_at = datetime.now()
            arrival.status = "INSPECTED"

        return self.get_detail(inbound_id)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _lock(self, inbound_id: int) -> Inbound:
        inbound = self.repo.get_for_update(inbound_id)
        if inbound is None:
            raise BizError(BizCode.NOT_FOUND, f"入库单不存在：id={inbound_id}")
        return inbound

    def _resolve_batch(
        self, line: InboundItemIn, po_item: PurchaseOrderItem, po: PurchaseOrder
    ) -> Batch:
        """确定入库行落在哪个批次上：已有批次直接用，否则按批号取或建。"""
        if line.batch_id is not None:
            batch = self.batch_repo.get_or_404(line.batch_id, "批次")
            if batch.drug_id != po_item.drug_id:
                # 批次与药品对不上是最危险的一类错：串批后追溯会指错药
                raise BizError(
                    BizCode.PARAM_ERROR,
                    f"批次「{batch.batch_no}」属于药品 id={batch.drug_id}，"
                    f"与采购明细的药品 id={po_item.drug_id} 不一致",
                )
            return batch

        return self.batch_repo.get_or_create(
            drug_id=po_item.drug_id,
            batch_no=line.batch_no,
            production_date=line.production_date,
            expiry_date=line.expiry_date,
            # 供应商取采购单上的：批次来源就是这张采购单的供应商
            supplier_id=po.supplier_id,
            # 成本取采购明细快照：首批发货价格即批次成本
            unit_cost=po_item.unit_cost,
        )

    def _apply_item(self, inbound: Inbound, item: InboundItem, operator_id: int) -> None:
        """把一行入库明细落到库存：锁批次 → 锁/建库存行 → 加减数量 → 写流水 → 推进累计量。"""
        # 1) 锁批次行：同一批次的入库存变动串行化
        batch = self.batch_repo.get_for_update(item.batch_id)
        if batch is None:
            raise BizError(BizCode.NOT_FOUND, f"批次不存在：id={item.batch_id}")

        # 2) 锁库存行（不存在则建 0 行）。批次已锁，所以"建行"不会与并发撞唯一键
        row = self.inv_repo.get_row_for_update(item.batch_id, item.location_id)
        if row is None:
            row = self.inv_repo.add_row(item.batch_id, item.location_id)
            # 立刻 flush：同一张入库单里若有两行落到同一(批次,库位)，后面那行要能查到它
            self.db.flush()

        # 3) 可售判定：质检合格 **且** 批次状态正常，才进可售池
        sellable = item.qc_result == "PASS" and batch.status == "NORMAL"
        if sellable:
            row.qty_available += item.qty
        else:
            row.qty_frozen += item.qty
            if item.qc_result == "FAIL" and batch.status == "NORMAL":
                # 一个批次里出现不合格行，整批转隔离：同批次其它库存不能再卖
                batch.status = "QUARANTINE"
        # 账面量 = 可售 + 冻结（DDL 有 CHECK 兜底），两边都加，账面必然同步增长
        row.qty_on_hand += item.qty

        # 4) 写流水：余额与流水必须同增，否则对账立刻不平
        self.db.add(
            StockLedger(
                ledger_no=next_doc_no(self.db, LG_PREFIX),
                biz_type=_BIZ_PURCHASE_IN,
                biz_no=inbound.inbound_no,
                biz_item_id=item.id,
                batch_id=item.batch_id,
                location_id=item.location_id,
                direction=1,  # 1 入库
                change_qty=item.qty,
                balance_after=row.qty_on_hand,  # 变动后的账面量，供逐笔验算
                unit_cost=item.unit_cost,
                operator_id=operator_id,
                # 幂等键：业务:单号:明细:库位。状态检查是第一道闸，唯一键是第二道
                idem_key=f"PIN:{inbound.inbound_no}:{item.id}:{item.location_id}",
                remark="验收入库（合格）" if sellable else "验收入库（隔离）",
            )
        )

        # 5) 推进累计到货量：条件更新，影响行数 0 说明超收
        if self.po_item_repo.add_arrived_qty(item.po_item_id, item.qty) == 0:
            raise BizError(
                BizCode.QTY_OVERFLOW,
                f"采购明细 {item.po_item_id} 本次入库 {item.qty} 超过剩余可到货量，"
                "请核对采购单与到货数量",
            )

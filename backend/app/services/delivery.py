"""出库服务：扣库存、写流水、推进累计发货量、生成应收。

这是 P4 真正"动手"的一步，也是整个系统并发压力最集中的地方。

**一次出库确认要做四件事，且必须在一个事务里：**
1. 扣 `inventory` 的可售量与账面量（余额）；
2. 写一条 `stock_ledger`（SALE_OUT，direction = -1），带变动后账面量；
3. 推进 `sales_order_item.shipped_qty`（累计发货量，条件更新防超发）；
4. 生成 `receivable`（出库即形成应收），并推进销售单状态。

任何一步失败都整单回滚。只扣库存不写流水，账立刻对不平；
只写应收不扣库存，就会出现"卖了货但仓库还有"的假账。

**防超卖的锁顺序**（与入库保持同一方向，避免死锁）：
    出库单 → 销售单 → 批次（升序）→ 库存行（按 (batch, location) 升序）→ 销售明细
先锁批次再锁库存行，是因为库存行可能不存在（没货的批次该库位没有行），
对不存在的行加锁加不住，而批次行一定存在，用它当互斥点是可靠的。

**为什么扣减用行锁而不是乐观锁？**
"读可售量 → 判断够不够 → 扣减"三步必须原子。`SELECT ... FOR UPDATE`
把这三步串行化，第二个人拿到锁时读到的是扣减后的余额，自然报 3001。
乐观锁版本号需要应用层写重试循环，代码更长，出错更难讲清。

**可售判定的扩展（P4 相对 P3 的新增）**：
P3 入库时只有"质检合格 + 批次 NORMAL"才进可售池；
出库时还要再判一次"是否过期"——库里的可售量可能是很久以前入的，
从入库到出库之间批次会过期、也可能被召回隔离。
所以确认时重新读批次，`status = NORMAL` 且 `expiry_date >= 今天` 才允许出库。
"""

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.exceptions import BizError
from app.core.numbering import DELIVERY as DL_PREFIX
from app.core.numbering import RECEIVABLE as RE_PREFIX
from app.core.numbering import STOCK_LEDGER as LG_PREFIX
from app.core.numbering import next_doc_no
from app.core.response import BizCode
from app.core.timeutil import local_naive
from app.models.finance import Receivable
from app.models.inventory import StockLedger
from app.models.sales import Delivery, DeliveryItem, SalesOrder
from app.repositories.base import DEFAULT_PAGE_SIZE
from app.repositories.batch import BatchRepository
from app.repositories.finance import ReceivableRepository
from app.repositories.inventory import InventoryRepository
from app.repositories.masterdata import CustomerRepository, LocationRepository
from app.repositories.sales import (
    DeliveryItemRepository,
    DeliveryRepository,
    SalesOrderItemRepository,
    SalesOrderRepository,
)
from app.schemas.sales import DeliverPayload, DeliveryCreate
from app.services.state import DELIVERY, SALES_ORDER, ensure_transition

# 与 DDL 的 CHECK 约束一致
_BIZ_SALE_OUT = "SALE_OUT"
_AMOUNT_STEP = Decimal("0.01")
# 账期天数：DDL 的 customer 表只有 settle_type（CASH/CREDIT），没有账期天数，
# 所以先用常量 30 天。要按客户差异化时，再加一列/一个配置项即可。
_CREDIT_DAYS = 30


class DeliveryService:
    """出库草稿、出库确认、一站式发货。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = DeliveryRepository(db)
        self.item_repo = DeliveryItemRepository(db)
        self.so_repo = SalesOrderRepository(db)
        self.so_item_repo = SalesOrderItemRepository(db)
        self.batch_repo = BatchRepository(db)
        self.inv_repo = InventoryRepository(db)
        self.location_repo = LocationRepository(db)
        self.customer_repo = CustomerRepository(db)
        self.receivable_repo = ReceivableRepository(db)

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
        so_id: int | None = None,
    ):
        filters = []
        if so_id is not None:
            filters.append(Delivery.so_id == so_id)
        stmt = self.repo.list_stmt(keyword=keyword, status=status, extra_filters=filters)
        return self.repo.paginate(stmt, page, page_size)

    def get_detail(self, delivery_id: int) -> Delivery:
        delivery = self.repo.get_detail(delivery_id)
        if delivery is None:
            raise BizError(BizCode.NOT_FOUND, f"出库单不存在：id={delivery_id}")
        return delivery

    # ------------------------------------------------------------------
    # 建单（DRAFT）
    # ------------------------------------------------------------------
    def create(self, payload: DeliveryCreate, operator_id: int) -> Delivery:
        """建出库草稿：选好拣货库位与数量，但**不动库存**。

        草稿阶段只做"这单说不说得通"的校验：销售单已分配、明细归属正确、
        本次数量不超过未发量、库位可用。真正的扣减在 confirm。
        """
        with transaction(self.db):
            so = self.so_repo.get_or_404(payload.so_id, "销售单")
            self._ensure_can_deliver(so)

            delivery = self._build(so, payload.items, payload.remark, operator_id)
            if payload.shipped_at is not None:
                delivery.shipped_at = local_naive(payload.shipped_at)
            self.db.add(delivery)
            self.db.flush()

        return self.get_detail(delivery.id)

    # ------------------------------------------------------------------
    # 确认出库（真正记账 + 生成应收）
    # ------------------------------------------------------------------
    def confirm(self, delivery_id: int, operator_id: int) -> Delivery:
        """确认出库：DRAFT → CONFIRMED。"""
        with transaction(self.db):
            delivery = self._lock(delivery_id)
            ensure_transition(DELIVERY, delivery.status, "CONFIRMED")
            self._confirm_in_tx(delivery, operator_id)

        return self.get_detail(delivery_id)

    def deliver_now(self, so_id: int, payload: DeliverPayload, operator_id: int) -> Delivery:
        """一站式发货：建单 + 确认在同一个事务里完成。

        对应设计文档的 `POST /sales-orders/{id}/deliver`：
        仓管不需要先存草稿再点确认，一次提交就能把货发出去。
        实现上复用了 _build + _confirm_in_tx，两条路径的校验完全一致，
        不会出现"草稿确认"和"直接发货"两套规则。
        """
        with transaction(self.db):
            # 先锁销售单：建单与确认期间不允许别人改动它的状态
            so = self.so_repo.get_for_update(so_id)
            if so is None:
                raise BizError(BizCode.NOT_FOUND, f"销售单不存在：id={so_id}")
            self._ensure_can_deliver(so)

            delivery = self._build(so, payload.items, payload.remark, operator_id)
            if payload.shipped_at is not None:
                delivery.shipped_at = local_naive(payload.shipped_at)
            self.db.add(delivery)
            # flush：先拿到出库单与明细的主键，流水要用明细 id 做 biz_item_id
            self.db.flush()
            self._confirm_in_tx(delivery, operator_id, so=so)

        return self.get_detail(delivery.id)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _lock(self, delivery_id: int) -> Delivery:
        delivery = self.repo.get_for_update(delivery_id)
        if delivery is None:
            raise BizError(BizCode.NOT_FOUND, f"出库单不存在：id={delivery_id}")
        return delivery

    @staticmethod
    def _ensure_can_deliver(so: SalesOrder) -> None:
        """只有已分配/部分发货的销售单能出库。

        NEW 还没提交（没做占量校验），直接发货会绕过整个分配环节；
        SHIPPED / CLOSED / CANCELLED 则没有可发的量。
        """
        if so.status not in ("ALLOCATED", "PARTIAL"):
            raise BizError(
                BizCode.STATE_NOT_ALLOWED,
                f"销售单当前状态 {so.status}，不能出库（需 ALLOCATED / PARTIAL，"
                "请先提交销售单）",
            )

    def _build(
        self,
        so: SalesOrder,
        lines: list,
        remark: str | None,
        operator_id: int,
    ) -> Delivery:
        """组装出库单与明细（不落库，由调用方 add + flush）。

        成本快照取自批次（batch.unit_cost），不取销售单价：
        unit_cost 算出库成本与毛利，unit_price 是卖价，两者别混。
        """
        so_items = {item.id: item for item in self.so_item_repo.list_by_so(so.id)}
        if not so_items:
            raise BizError(BizCode.PARAM_ERROR, f"销售单 {so.order_no} 没有明细，无法出库")

        # 一次取回涉及的批次，避免逐行查库
        batches = self.batch_repo.list_by_ids([item.batch_id for item in so_items.values()])
        # 同一销售明细可能拆到多个库位，这里按明细累计本次出库量
        wanted: defaultdict[int, Decimal] = defaultdict(lambda: Decimal("0.000"))

        items: list[DeliveryItem] = []
        for line in lines:
            so_item = so_items.get(line.so_item_id)
            if so_item is None:
                raise BizError(
                    BizCode.PARAM_ERROR,
                    f"销售明细 {line.so_item_id} 不属于销售单 {so.order_no}",
                )

            location = self.location_repo.get_or_404(line.location_id, "库位")
            if location.status != 1:
                raise BizError(BizCode.STATE_NOT_ALLOWED, f"库位「{location.code}」已停用")

            wanted[so_item.id] += line.qty
            remaining = so_item.qty - so_item.shipped_qty
            # 草稿阶段的提前提示（非最终闸门）：真正的拦截在 confirm 的条件更新
            if wanted[so_item.id] > remaining:
                raise BizError(
                    BizCode.QTY_OVERFLOW,
                    f"「{so_item.drug_name}」本次出库合计 {wanted[so_item.id]}，"
                    f"超过未发量 {remaining}",
                )

            batch = batches.get(so_item.batch_id)
            if batch is None:
                raise BizError(BizCode.NOT_FOUND, f"批次不存在：id={so_item.batch_id}")

            items.append(
                DeliveryItem(
                    so_item_id=so_item.id,
                    # 批次由销售明细决定：出库不允许"换一批货发"，否则追溯链断掉
                    batch_id=so_item.batch_id,
                    location_id=location.id,
                    qty=line.qty,
                    unit_cost=batch.unit_cost,
                )
            )

        return Delivery(
            delivery_no=next_doc_no(self.db, DL_PREFIX),
            so_id=so.id,
            status="DRAFT",
            operator_id=operator_id,
            remark=remark,
            items=items,
        )

    def _confirm_in_tx(
        self,
        delivery: Delivery,
        operator_id: int,
        *,
        so: SalesOrder | None = None,
    ) -> None:
        """确认出库的核心逻辑（调用方已在事务内）。

        so 由调用方传入时表示已经锁过销售单（deliver_now 路径）；
        否则在这里锁。
        """
        if so is None:
            so = self.so_repo.get_for_update(delivery.so_id)
            if so is None:
                raise BizError(BizCode.NOT_FOUND, f"销售单不存在：id={delivery.so_id}")
            self._ensure_can_deliver(so)

        items: list[DeliveryItem] = list(delivery.items)

        # 1) 锁批次（升序）并复检可售：建单到确认之间批次可能过期/被召回
        for batch_id in sorted({item.batch_id for item in items}):
            batch = self.batch_repo.get_for_update(batch_id)
            if batch is None:
                raise BizError(BizCode.NOT_FOUND, f"批次不存在：id={batch_id}")
            if batch.status != "NORMAL":
                raise BizError(
                    BizCode.BATCH_NOT_SELLABLE,
                    f"批次「{batch.batch_no}」状态为 {batch.status}，不可出库",
                )
            if batch.expiry_date < date.today():
                raise BizError(
                    BizCode.BATCH_NOT_SELLABLE,
                    f"批次「{batch.batch_no}」已于 {batch.expiry_date} 过期，不可出库",
                )

        # 2) 按 (batch, location) 升序锁库存行：所有出库线程以同一顺序加锁，不会死锁
        pairs = sorted({(item.batch_id, item.location_id) for item in items})
        rows = {pair: self.inv_repo.get_row_for_update(*pair) for pair in pairs}

        # 3) 逐行扣减 + 写流水 + 推进累计发货量
        for item in items:
            row = rows[(item.batch_id, item.location_id)]
            available = row.qty_available if row is not None else Decimal("0.000")
            if row is None or available < item.qty:
                # 这是防超卖的最后一道：行锁内的可售量不够，整单回滚
                raise BizError(
                    BizCode.STOCK_NOT_ENOUGH,
                    f"批次 id={item.batch_id} 在库位 id={item.location_id} "
                    f"可售 {available}，本次需出库 {item.qty}",
                    data={
                        "batch_id": item.batch_id,
                        "location_id": item.location_id,
                        "available": str(available),
                        "required": str(item.qty),
                    },
                )

            row.qty_available -= item.qty
            row.qty_on_hand -= item.qty
            # 乐观锁版本号跟着 +1：即便以后有人用版本号做校验，也不会读到旧版本
            row.version += 1

            self.db.add(
                StockLedger(
                    ledger_no=next_doc_no(self.db, LG_PREFIX),
                    biz_type=_BIZ_SALE_OUT,
                    biz_no=delivery.delivery_no,
                    biz_item_id=item.id,
                    batch_id=item.batch_id,
                    location_id=item.location_id,
                    direction=-1,  # -1 出库
                    change_qty=item.qty,
                    balance_after=row.qty_on_hand,  # 变动后的账面量，供逐笔验算
                    unit_cost=item.unit_cost,
                    operator_id=operator_id,
                    # 幂等键：OUT:出库单号:明细 id。与状态机双保险
                    idem_key=f"OUT:{delivery.delivery_no}:{item.id}",
                    remark="销售出库",
                )
            )

            if self.so_item_repo.add_shipped_qty(item.so_item_id, item.qty) == 0:
                raise BizError(
                    BizCode.QTY_OVERFLOW,
                    f"销售明细 {item.so_item_id} 本次出库 {item.qty} 超过未发量，"
                    "请核对销售单与出库数量",
                )

        # 4) 销售单状态：全部发完 → SHIPPED；还有剩余 → PARTIAL
        remaining = self.so_item_repo.remaining_qty(so.id)
        target = "SHIPPED" if remaining == 0 else "PARTIAL"
        if so.status != target:
            ensure_transition(SALES_ORDER, so.status, target)
            so.status = target

        # 5) 出库单落状态与发货时间（草稿已有时间则保留，支持补录历史）
        delivery.status = "CONFIRMED"
        if delivery.shipped_at is None:
            delivery.shipped_at = datetime.now()

        # 6) 生成应收：出库确认即形成债权
        self._create_receivable(delivery, so)

    def _create_receivable(self, delivery: Delivery, so: SalesOrder) -> None:
        """按出库金额生成应收。

        金额取**销售单价快照**（sales_order_item.unit_price），不是成本：
        应收是"客户欠我多少"，与成本、毛利无关。
        一张出库单一条应收，由 uk_ar_source 兜底——
        重复出库在状态机就被拦住，唯一键只是最后一道保险。
        """
        existing = self.receivable_repo.get_by_source("DELIVERY", delivery.id)
        if existing is not None:
            raise BizError(
                BizCode.DUPLICATE_SUBMIT,
                f"出库单 {delivery.delivery_no} 已生成应收 {existing.receivable_no}",
                data={"receivable_no": existing.receivable_no},
            )

        so_items = {item.id: item for item in self.so_item_repo.list_by_so(so.id)}
        amount = Decimal("0.00")
        for item in delivery.items:
            so_item = so_items.get(item.so_item_id)
            if so_item is None:
                # 明细与销售单对不上属于数据异常，宁可报错也不要生成错金额的应收
                raise BizError(
                    BizCode.NOT_FOUND,
                    f"销售明细不存在：id={item.so_item_id}",
                )
            amount += (item.qty * so_item.unit_price).quantize(
                _AMOUNT_STEP, ROUND_HALF_UP
            )

        customer = self.customer_repo.get_or_404(so.customer_id, "客户")
        shipped_on = delivery.shipped_at.date()
        # 现结客户当天到期；账期客户按 30 天计
        due_date = (
            shipped_on
            if customer.settle_type == "CASH"
            else shipped_on + timedelta(days=_CREDIT_DAYS)
        )

        self.db.add(
            Receivable(
                receivable_no=next_doc_no(self.db, RE_PREFIX),
                customer_id=so.customer_id,
                source_type="DELIVERY",
                source_id=delivery.id,
                amount=amount,
                received_amount=Decimal("0.00"),
                status="UNPAID",
                due_date=due_date,
                remark=f"{so.order_no} 出库应收",
            )
        )

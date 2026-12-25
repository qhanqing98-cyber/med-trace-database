"""销售订单服务：下单、提交（分配）、取消、FEFO 候选。

P4 的业务主线是"承诺卖货 → 实际发货 → 形成应收"，本文件负责前半段。

**为什么下单不校验库存，提交才校验？**
草稿（NEW）是销售员在谈单过程中随时保存的，此时不该占用库存——
否则一张废弃的草稿会把货"锁死"，仓库看得见卖不掉。
提交（ALLOCATED）才是"我对这单负责"的动作：此时才逐批次校验可分配量、占量。
所以 NEW 不进入"已分配量"的统计，ALLOCATED / PARTIAL 才进入。

**分配校验为什么按批次总量，不按库位？**
下单时只知道卖哪一批，不知道从哪个库位拣（同一批货可能分散在多个库位）。
库位级的精确校验与扣减留到出库确认，那里有行锁和 3001。
两层各司其职：提交挡"明显超卖"，出库挡"最后一刻的真实库存"。

**并发下两个人同时提交同一批次怎么办？**
校验前先对涉及的批次行 `SELECT ... FOR UPDATE`（按 batch_id 升序，防死锁）。
两个提交就按批次排队：后一个拿到锁时，前一个已经提交，它算出的已分配量
自然包含前一个，于是正常报 3001，而不是两单都"校验通过"。
"""

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.exceptions import BizError
from app.core.numbering import SALES_ORDER as SO_PREFIX
from app.core.numbering import next_doc_no
from app.core.response import BizCode
from app.models.sales import SalesOrder, SalesOrderItem
from app.repositories.base import DEFAULT_PAGE_SIZE
from app.repositories.batch import BatchRepository
from app.repositories.masterdata import CustomerRepository, DrugRepository, LocationRepository
from app.repositories.sales import SalesOrderItemRepository, SalesOrderRepository
from app.schemas.sales import SalesOrderCreate
from app.services.state import SALES_ORDER, ensure_transition

# 与 DDL 的列定义一一对应：金额 DECIMAL(14,2)
_AMOUNT_STEP = Decimal("0.01")
# sys_config 里没有 expiring_days 时的兜底值，与 01_user_config.sql 的种子一致
_EXPIRING_FALLBACK = 90


class SalesOrderService:
    """一个方法 = 一个业务动作 = 一个事务。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = SalesOrderRepository(db)
        self.item_repo = SalesOrderItemRepository(db)
        self.customer_repo = CustomerRepository(db)
        self.drug_repo = DrugRepository(db)
        self.batch_repo = BatchRepository(db)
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
        customer_id: int | None = None,
    ):
        """分页列表：单号前缀 + 状态 + 客户。排序与分页上限由基类统一。"""
        filters = []
        if customer_id is not None:
            filters.append(SalesOrder.customer_id == customer_id)
        stmt = self.repo.list_stmt(keyword=keyword, status=status, extra_filters=filters)
        return self.repo.paginate(stmt, page, page_size)

    def get_detail(self, so_id: int) -> SalesOrder:
        """详情（带明细）。不存在抛 2001，避免把 None 传给出参模型炸成 500。"""
        order = self.repo.get_detail(so_id)
        if order is None:
            raise BizError(BizCode.NOT_FOUND, f"销售单不存在：id={so_id}")
        return order

    def candidates(
        self,
        drug_id: int,
        *,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ):
        """FEFO 候选：某药品当前可卖的批次，按有效期升序。

        返回的是"读模型行"，字段含义见 schemas/sales.py 的 CandidateOut：
        可售量、已被占用、还能承诺的量，三个数放在一起才解释得清。
        临期判断在这里做（is_expiring），因为阈值来自 sys_config，
        且时间基准必须在服务端。
        """
        self.drug_repo.get_or_404(drug_id, "药品")

        stmt = self.repo.candidate_stmt(drug_id)
        rows, total, page, page_size = self.repo.paginate_rows(stmt, page, page_size)

        expiring_days = self._expiring_days()
        items = []
        for row in rows:
            data = dict(row._mapping)
            available = Decimal(data["qty_available"])
            allocated = Decimal(data["qty_allocated"])
            # 已分配可能因为"先分配后盘点"而超过可售，展示时不能出现负库存
            sellable = available - allocated
            data["qty_sellable"] = sellable if sellable > 0 else Decimal("0.000")
            # 0 表示当天到期（按业务口径仍可售），负数已经过期、被 SQL 过滤掉了
            data["is_expiring"] = data["days_to_expiry"] <= expiring_days
            items.append(data)
        return items, total, page, page_size

    # ------------------------------------------------------------------
    # 写
    # ------------------------------------------------------------------
    def create(self, payload: SalesOrderCreate, operator_id: int) -> SalesOrder:
        """新建销售单（NEW，草稿）。

        草稿只做"这单说不说得通"的校验：客户在营、药品在营、批次属于该药品
        且可售（未过期、未隔离）。**不校验库存**——那是提交的事。

        快照与金额在这一步定死：drug_name / drug_spec / base_unit 抄自主数据，
        amount = qty × unit_price 由服务端算，之后药品改名也不影响这张单。
        """
        with transaction(self.db):
            customer = self.customer_repo.get_or_404(payload.customer_id, "客户")
            if not customer.is_active:
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED, f"客户「{customer.name}」已停用，不能下单"
                )

            # 一次取回全部药品与批次：明细再多也只有 2 条 SQL
            drugs = self.drug_repo.list_by_ids([line.drug_id for line in payload.items])
            batches = self.batch_repo.list_by_ids([line.batch_id for line in payload.items])
            missing_drugs = sorted({line.drug_id for line in payload.items} - set(drugs))
            if missing_drugs:
                raise BizError(BizCode.NOT_FOUND, f"药品不存在：id={missing_drugs}")

            items: list[SalesOrderItem] = []
            total = Decimal("0.00")
            for line in payload.items:
                drug = drugs[line.drug_id]
                if not drug.is_active:
                    raise BizError(
                        BizCode.STATE_NOT_ALLOWED,
                        f"药品「{drug.generic_name}」已停用，不能销售",
                    )

                batch = batches.get(line.batch_id)
                if batch is None:
                    raise BizError(BizCode.NOT_FOUND, f"批次不存在：id={line.batch_id}")
                if batch.drug_id != drug.id:
                    # 串批是最危险的一类错：卖错药、追溯指错批
                    raise BizError(
                        BizCode.PARAM_ERROR,
                        f"批次「{batch.batch_no}」属于药品 id={batch.drug_id}，"
                        f"与所选药品 id={drug.id} 不一致",
                    )
                self._ensure_batch_sellable(batch)

                if line.location_id is not None:
                    location = self.location_repo.get_or_404(line.location_id, "库位")
                    if location.status != 1:
                        raise BizError(
                            BizCode.STATE_NOT_ALLOWED, f"库位「{location.code}」已停用"
                        )

                amount = (line.qty * line.unit_price).quantize(
                    _AMOUNT_STEP, ROUND_HALF_UP
                )
                items.append(
                    SalesOrderItem(
                        drug_id=drug.id,
                        batch_id=batch.id,
                        location_id=line.location_id,
                        # ---- 快照：抄主数据，之后不再跟随主数据变化 ----
                        drug_name=drug.generic_name,
                        drug_spec=drug.spec,
                        base_unit=drug.base_unit,
                        qty=line.qty,
                        unit_price=line.unit_price,
                        amount=amount,
                        # shipped_qty / returned_qty 由模型默认 0，不接受前端传入
                    )
                )
                total += amount

            order = SalesOrder(
                # 单号在事务内取：计数器行锁与本次插入同生共死，不重号不跳号
                order_no=next_doc_no(self.db, SO_PREFIX),
                customer_id=customer.id,
                status="NEW",
                total_amount=total,
                remark=payload.remark,
                created_by=operator_id,
                items=items,
            )
            self.db.add(order)

        return self.get_detail(order.id)

    def submit(self, so_id: int) -> SalesOrder:
        """提交销售单：NEW → ALLOCATED，同时完成"占量"校验。

        按批次汇总本单需求，逐批次（升序）锁行后检查：
            需求 ≤ 可售合计 − 其它未发完订单的占用
        全部通过才置 ALLOCATED。任何一批不够就整单报 3001，
        不会出现"一半分配成功"的中间态。
        """
        with transaction(self.db):
            order = self._lock(so_id)
            ensure_transition(SALES_ORDER, order.status, "ALLOCATED")

            items = self.item_repo.list_by_so(so_id)
            if not items:
                raise BizError(BizCode.PARAM_ERROR, "销售单没有明细，不能提交")

            # 同一批次可能出现在多行（不同库位/不同价格），先按批次汇总需求
            wanted: defaultdict[int, Decimal] = defaultdict(lambda: Decimal("0.000"))
            for item in items:
                wanted[item.batch_id] += item.qty - item.shipped_qty

            # 升序锁批次：与出库、入库的加锁顺序一致，避免两个方向交叉等待
            for batch_id in sorted(wanted):
                batch = self.batch_repo.get_for_update(batch_id)
                if batch is None:
                    raise BizError(BizCode.NOT_FOUND, f"批次不存在：id={batch_id}")
                self._ensure_batch_sellable(batch)

                available = sum(
                    (row.qty_available for row in self.item_repo.lock_batch_stock(batch_id)),
                    Decimal("0.000"),
                )
                # 已分配量同样用"加锁后的当前读"现算，排除本单自己：
                # 重新提交时不能把自己的占用算成"别人占的"。
                # 若用普通 SELECT，REPEATABLE READ 的快照会让并发提交都看不到
                # 对方刚提交的占用，10 张单能同时"分配成功"（实测踩过）。
                allocated = sum(
                    (
                        item.qty - item.shipped_qty
                        for item in self.item_repo.lock_open_items(batch_id)
                        if item.so_id != so_id
                    ),
                    Decimal("0.000"),
                )
                free = available - allocated
                if wanted[batch_id] > free:
                    raise BizError(
                        BizCode.STOCK_NOT_ENOUGH,
                        f"批次「{batch.batch_no}」可分配不足：本单需要 {wanted[batch_id]}，"
                        f"可分配 {free}（可售 {available}，已被其它订单占用 {allocated}）",
                        data={
                            "batch_id": batch_id,
                            "batch_no": batch.batch_no,
                            "required": str(wanted[batch_id]),
                            "available": str(available),
                            "allocated": str(allocated),
                        },
                    )

            order.status = "ALLOCATED"

        return self.get_detail(so_id)

    def cancel(self, so_id: int) -> SalesOrder:
        """取消销售单：NEW / ALLOCATED → CANCELLED。

        一旦发过货就不能取消（PARTIAL / SHIPPED 在状态机里已经不允许）：
        已出库的货必须有销售依据，只能走退货流程，不能把单据抹掉。
        取消 ALLOCATED 的单会自动释放占量——占量是现算的，不需要额外动作。
        """
        with transaction(self.db):
            order = self._lock(so_id)
            ensure_transition(SALES_ORDER, order.status, "CANCELLED")

            shipped = sum(
                (item.shipped_qty for item in self.item_repo.list_by_so(so_id)),
                Decimal("0.000"),
            )
            if shipped > 0:
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"销售单已发货 {shipped}，不能取消；请走退货流程",
                )
            order.status = "CANCELLED"

        return self.get_detail(so_id)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _lock(self, so_id: int) -> SalesOrder:
        """锁单头并判存在。状态迁移前必须先拿到行锁。"""
        order = self.repo.get_for_update(so_id)
        if order is None:
            raise BizError(BizCode.NOT_FOUND, f"销售单不存在：id={so_id}")
        return order

    @staticmethod
    def _ensure_batch_sellable(batch) -> None:
        """批次可售判定的唯一入口：状态正常 + 未过期（当天仍可售）。

        两个检查都归到 3003（批次不可售），因为对用户来说结论一致：
        "这批货不能卖"，具体原因写在提示里。
        批次与药品是否匹配由调用方先判（那是参数错误 1001，不是可售性问题）。
        """
        if batch.status != "NORMAL":
            raise BizError(
                BizCode.BATCH_NOT_SELLABLE,
                f"批次「{batch.batch_no}」状态为 {batch.status}，不可销售",
            )
        # expiry_date 当天仍可售，次日起失效：所以用 < 今天 判过期
        if batch.expiry_date < date.today():
            raise BizError(
                BizCode.BATCH_NOT_SELLABLE,
                f"批次「{batch.batch_no}」已于 {batch.expiry_date} 过期，不可销售",
            )

    def _expiring_days(self) -> int:
        """临期阈值：读 sys_config.expiring_days（业务参数，不写死在代码里）。

        sys_config 目前没有对应的 ORM 模型（它是系统内部表，没有 CRUD 需求），
        所以这里用一条只读 SQL 取单个键；取不到或不是整数就退回 90 天，
        保证接口在任何配置状态下都能用。
        """
        value = self.db.scalar(
            text("SELECT config_value FROM sys_config WHERE config_key = 'expiring_days'")
        )
        try:
            return int(value)
        except (TypeError, ValueError):
            return _EXPIRING_FALLBACK

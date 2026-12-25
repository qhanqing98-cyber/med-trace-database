"""采购订单服务：下单、提交、取消。

这一步的核心不是 CRUD，而是把三件事做对：

1. **单位换算只在一个地方发生**。入参的数量/单价按"包装单位"（箱）给，
   库里的 qty / unit_cost 按基本单位（盒）记。换算、四舍五入、金额汇总
   全部在 create 里完成；任何其它入口都不允许再自己乘一次 factor。

2. **快照在下单当刻写入**。药品名、规格、基本单位从主数据抄进明细行，
   以后药品改名、改规格，这张单仍然是当时的样子——单据是历史凭证。

3. **状态只能沿状态机走**。提交与取消都先锁单头（SELECT ... FOR UPDATE），
   再用 ensure_transition 判断；两个人同时点同一个按钮，第二个人
   会被锁挡住，等拿到锁时状态已变，于是正常报 2002 而不是重复提交。

金额口径（与 DDL 注释一致）：
    qty_base   = 数量 × 换算系数      —— 保留 3 位（DECIMAL(14,3)）
    unit_cost  = 包装单价 ÷ 换算系数  —— 保留 4 位（DECIMAL(14,4)）
    amount     = qty_base × unit_cost —— 保留 2 位（DECIMAL(14,2)）
    total      = Σ amount             —— 由明细汇总，前端不传
先定成本再算金额，才能保证"金额 = 数量 × 成本"在任何报表里都逐行对得上。
"""

from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.exceptions import BizError
from app.core.numbering import PURCHASE_ORDER as PO_PREFIX
from app.core.numbering import next_doc_no
from app.core.response import BizCode
from app.models.masterdata import Drug
from app.models.purchase import PurchaseOrder, PurchaseOrderItem
from app.repositories.base import DEFAULT_PAGE_SIZE
from app.repositories.masterdata import DrugRepository, SupplierRepository
from app.repositories.purchase import PurchaseOrderItemRepository, PurchaseOrderRepository
from app.schemas.purchase import PurchaseOrderCreate
from app.services.state import PURCHASE_ORDER, ensure_transition

# 三个精度常量，与 DDL 的列定义一一对应；改这里等于改表结构，必须同步
_QTY_STEP = Decimal("0.001")  # DECIMAL(14,3)
_COST_STEP = Decimal("0.0001")  # DECIMAL(14,4)
_AMOUNT_STEP = Decimal("0.01")  # DECIMAL(14,2)


class PurchaseOrderService:
    """一个方法 = 一个业务动作 = 一个事务。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = PurchaseOrderRepository(db)
        self.item_repo = PurchaseOrderItemRepository(db)
        self.drug_repo = DrugRepository(db)
        self.supplier_repo = SupplierRepository(db)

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
        supplier_id: int | None = None,
    ):
        """分页列表：单号前缀 + 状态 + 供应商。

        仍走仓储的通用 list_stmt，排序（新单在前）与分页上限都由基类统一，
        不会出现"这个列表能拉全表"的问题。
        """
        filters = []
        if supplier_id is not None:
            filters.append(PurchaseOrder.supplier_id == supplier_id)
        stmt = self.repo.list_stmt(keyword=keyword, status=status, extra_filters=filters)
        return self.repo.paginate(stmt, page, page_size)

    def get_detail(self, po_id: int) -> PurchaseOrder:
        """详情（带明细）。不存在抛 2001，避免路由把 None 传给出参模型炸成 500。"""
        order = self.repo.get_detail(po_id)
        if order is None:
            raise BizError(BizCode.NOT_FOUND, f"采购单不存在：id={po_id}")
        return order

    # ------------------------------------------------------------------
    # 写
    # ------------------------------------------------------------------
    def create(self, payload: PurchaseOrderCreate, operator_id: int) -> PurchaseOrder:
        """新建采购单（DRAFT）。

        整个过程在一个事务里：查供应商 → 批量取药品与包装 → 逐行换算 →
        取单号 → 单头与明细一起落库。任何一行不合法，整张单不建，
        不会留下"半张单"。
        """
        with transaction(self.db):
            supplier = self.supplier_repo.get_or_404(payload.supplier_id, "供应商")
            if not supplier.is_active:
                # 停用的供应商不能再出现在新单据上：历史单据照旧可查
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED, f"供应商「{supplier.name}」已停用，不能下单"
                )

            # 一次 IN 查询取回全部药品与包装，明细再多也只有 2 条 SQL
            drugs = self._load_drugs([line.drug_id for line in payload.items])

            items: list[PurchaseOrderItem] = []
            total = Decimal("0.00")
            for line in payload.items:
                drug = drugs[line.drug_id]
                factor = self._resolve_factor(drug, line.pack_unit)

                # 换算成基本单位：库存只有这一套口径
                qty = (line.qty * factor).quantize(_QTY_STEP, ROUND_HALF_UP)
                if qty <= 0:
                    # 例如 0.0001 箱 × 系数 1，四舍五入后为 0，会被 ck_poi_qty 拒掉；
                    # 与其让数据库报 3819，不如在这里说清楚
                    raise BizError(
                        BizCode.PARAM_ERROR,
                        f"药品「{drug.generic_name}」换算后的采购数量为 0，请调整数量或单位",
                    )

                unit_cost = (line.unit_price / factor).quantize(_COST_STEP, ROUND_HALF_UP)
                amount = (qty * unit_cost).quantize(_AMOUNT_STEP, ROUND_HALF_UP)

                items.append(
                    PurchaseOrderItem(
                        drug_id=drug.id,
                        # ---- 快照：抄主数据，之后不再跟随主数据变化 ----
                        drug_name=drug.generic_name,
                        drug_spec=drug.spec,
                        base_unit=drug.base_unit,
                        pack_unit=line.pack_unit or drug.base_unit,
                        factor=factor,
                        qty=qty,
                        unit_price=line.unit_price,
                        unit_cost=unit_cost,
                        amount=amount,
                        # arrived_qty 由模型默认 0，不接受前端传入
                        remark=line.remark,
                    )
                )
                total += amount

            order = PurchaseOrder(
                # 单号在事务内取：计数器行锁与本次插入同生共死，不重号不跳号
                order_no=next_doc_no(self.db, PO_PREFIX),
                supplier_id=supplier.id,
                status="DRAFT",
                total_amount=total,
                remark=payload.remark,
                created_by=operator_id,
                # 关系赋值：flush 时先插单头拿到 id，再用它插明细
                items=items,
            )
            self.db.add(order)

        # 事务已提交，再读一次详情把明细一起带出来（同时校验落库结果）
        return self.get_detail(order.id)

    def submit(self, po_id: int) -> PurchaseOrder:
        """提交采购单：DRAFT → SUBMITTED。

        提交后单据内容不再允许修改（改动只能取消重下），
        所以这里只做状态迁移与"必须有明细"的校验。
        """
        with transaction(self.db):
            order = self._lock(po_id)
            ensure_transition(PURCHASE_ORDER, order.status, "SUBMITTED")
            if not order.items:
                raise BizError(BizCode.PARAM_ERROR, "采购单没有明细，不能提交")
            order.status = "SUBMITTED"

        return self.get_detail(po_id)

    def cancel(self, po_id: int) -> PurchaseOrder:
        """取消采购单：DRAFT / SUBMITTED → CANCELLED。

        已经到过货的单不能取消：到货会推进 arrived_qty、影响库存与批次，
        把它标成"取消"会让已入库的货失去来源单据，追溯链断掉。
        这类单应该走"关闭"（CLOSED）而不是取消。
        """
        with transaction(self.db):
            order = self._lock(po_id)
            ensure_transition(PURCHASE_ORDER, order.status, "CANCELLED")

            arrived = sum((item.arrived_qty for item in order.items), Decimal("0.000"))
            if arrived > 0:
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"采购单已累计到货 {arrived}，不能取消；如不再采购请使用关闭",
                )
            order.status = "CANCELLED"

        return self.get_detail(po_id)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _lock(self, po_id: int) -> PurchaseOrder:
        """锁单头并判存在。状态迁移前必须先拿到行锁。"""
        order = self.repo.get_for_update(po_id)
        if order is None:
            raise BizError(BizCode.NOT_FOUND, f"采购单不存在：id={po_id}")
        return order

    def _load_drugs(self, drug_ids: list[int]) -> dict[int, Drug]:
        """批量取药品并校验：必须存在、必须在使用中。"""
        drugs = self.drug_repo.list_with_packs(drug_ids)
        missing = sorted(set(drug_ids) - set(drugs))
        if missing:
            raise BizError(BizCode.NOT_FOUND, f"药品不存在：id={missing}")
        for drug in drugs.values():
            if not drug.is_active:
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED, f"药品「{drug.generic_name}」已停用，不能采购"
                )
        return drugs

    @staticmethod
    def _resolve_factor(drug: Drug, pack_unit: str | None) -> Decimal:
        """确定"1 个录入单位 = 多少个基本单位"。

        不传 pack_unit 或传的就是基本单位 → 系数 1；
        传了就必须是该药品已维护的包装单位，否则报 1001 并列出可选值
        （让前端知道是"选错了单位"，而不是"数量不合法"）。
        """
        if pack_unit is None or pack_unit == drug.base_unit:
            return Decimal("1")

        for pack in drug.packs:
            if pack.pack_unit == pack_unit:
                return pack.factor

        available = "、".join(pack.pack_unit for pack in drug.packs) or drug.base_unit
        raise BizError(
            BizCode.PARAM_ERROR,
            f"药品「{drug.generic_name}」没有包装单位「{pack_unit}」，可选：{available}",
        )

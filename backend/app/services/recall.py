"""批次召回服务：冻结 → 通知 → 退回 → 处置 → 关闭（含取消）。

召回是整个系统里唯一"以批次为范围、影响所有客户"的动作。它的三步顺序
不能颠倒，原因是每一步解决的问题不同：

1. **冻结（止损）**：药已经流出去，仓里剩下的必须先锁死。冻结把每个库位的
   可售量搬进冻结量（账面量不变，流水 direction=0），同时把批次置为 RECALLED。
   此后 P4 出库、P5 退货放行的可售判定都会拒绝该批次——一处状态，处处生效。
2. **通知（找回）**：按"已确认出库"反查买过该批次的客户，每个客户一条通知单，
   通知数量 = 该客户该批次已购量。这个上限落库，之后客户再买也不改变本次口径。
   幂等靠 `UK(recall_id, customer_id)`：重复通知会撞唯一键，服务层按状态机
   先拦一道（NOTIFYING 再通知 → 3004）。
3. **退回**：客户退回的货只能进隔离仓（冻结量），绝不能回可售。
   退回量 ≤ 通知量，由条件更新和 DDL 的 ck_rn_returned 双重约束。
4. **处置（了结）**：销毁/退供应商会让账面量真正减少（direction=-1）；
   解除冻结只做账面归属变化（direction=0），但批次仍是 RECALLED，卖不出去。
5. **关闭**：要求每个通知单的退回量都已处置完（DDL 对账③），
   否则"已关闭但还有货没销毁"，质量档案就对不上。

取消只允许在 INITIATED：还没通知客户，撤销冻结不会造成"客户白退一趟"。
取消时按冻结流水原样解冻，并把批次恢复 NORMAL。
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.exceptions import BizError
from app.core.numbering import RECALL as RCL_PREFIX
from app.core.numbering import STOCK_LEDGER as LG_PREFIX
from app.core.numbering import next_doc_no
from app.core.response import BizCode
from app.models.inventory import StockLedger
from app.models.recall import Recall, RecallNotice
from app.repositories.base import DEFAULT_PAGE_SIZE
from app.repositories.batch import BatchRepository
from app.repositories.inventory import InventoryRepository
from app.repositories.masterdata import LocationRepository, WarehouseRepository
from app.repositories.recall import RecallNoticeRepository, RecallRepository
from app.schemas.recall import RecallCreate, RecallDisposeIn, RecallReturnIn
from app.services.state import RECALL, ensure_transition

# 召回在库存流水里的三种业务类型（DDL 的 ck_ledger_type 允许值）
_BIZ_FREEZE = "RECALL_FREEZE"
_BIZ_RETURN_IN = "RECALL_RETURN_IN"
_BIZ_DISPOSE = "RECALL_DISPOSE"


class RecallService:
    """召回全流程。一个动作一个事务。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = RecallRepository(db)
        self.notice_repo = RecallNoticeRepository(db)
        self.batch_repo = BatchRepository(db)
        self.inv_repo = InventoryRepository(db)
        self.location_repo = LocationRepository(db)
        self.warehouse_repo = WarehouseRepository(db)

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
        batch_id: int | None = None,
    ):
        filters = []
        if batch_id is not None:
            filters.append(Recall.batch_id == batch_id)
        stmt = self.repo.list_stmt(keyword=keyword, status=status, extra_filters=filters)
        return self.repo.paginate(stmt, page, page_size)

    def get_detail(self, recall_id: int) -> Recall:
        recall = self.repo.get_detail(recall_id)
        if recall is None:
            raise BizError(BizCode.NOT_FOUND, f"召回单不存在：id={recall_id}")
        return recall

    # ------------------------------------------------------------------
    # 发起召回（立即冻结）
    # ------------------------------------------------------------------
    def create(self, payload: RecallCreate, operator_id: int) -> Recall:
        """发起召回：冻结该批次全部库位的可售量，批次置 RECALLED。

        为什么要先锁批次行？
        "同一批次只能有一个进行中的召回"是一条跨行约束，数据库没有唯一键
        能表达（唯一键无法只约束进行中的状态）。所以用批次行锁把
        "查重 → 插入召回 → 冻结库存"串行化：两个人同时发起时，
        后一个拿到锁时已经能看到前一个的召回单，于是被 2002 拦下。
        """
        with transaction(self.db):
            batch = self.batch_repo.get_for_update(payload.batch_id)
            if batch is None:
                raise BizError(BizCode.NOT_FOUND, f"批次不存在：id={payload.batch_id}")
            if batch.status != "NORMAL":
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"批次「{batch.batch_no}」当前状态为 {batch.status}，"
                    "只有 NORMAL 批次才能发起召回",
                )

            active = self.repo.active_by_batch(batch.id)
            if active is not None:
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"批次「{batch.batch_no}」已有进行中的召回 {active.recall_no}，"
                    "请先完成或取消后再发起",
                    data={"recall_no": active.recall_no, "status": active.status},
                )

            recall_no = next_doc_no(self.db, RCL_PREFIX)

            # 冻结：按库位升序锁行，逐库位把可售搬进冻结（账面量不变）
            frozen_total = Decimal("0.000")
            for row in self.inv_repo.lock_batch_rows(batch.id):
                if row.qty_available <= 0:
                    continue
                amount = row.qty_available
                row.qty_frozen += amount
                row.qty_available = Decimal("0.000")
                row.version += 1
                frozen_total += amount
                self._add_ledger(
                    biz_type=_BIZ_FREEZE,
                    recall_no=recall_no,
                    batch_id=batch.id,
                    location_id=row.location_id,
                    direction=0,  # 可售 ↔ 冻结，账面量不变
                    qty=amount,
                    balance_after=row.qty_on_hand,
                    unit_cost=batch.unit_cost,
                    operator_id=operator_id,
                    idem_key=f"RCFZ:{recall_no}:{batch.id}:{row.location_id}",
                    remark="召回冻结（全局禁止出库）",
                )

            # 批次状态是"处处生效"的开关：出库、退货放行都会检查它
            batch.status = "RECALLED"

            recall = Recall(
                recall_no=recall_no,
                batch_id=batch.id,
                reason=payload.reason,
                level=payload.level,
                status="INITIATED",
                created_by=operator_id,
            )
            self.db.add(recall)

        return self.get_detail(recall.id)

    # ------------------------------------------------------------------
    # 通知客户（已售追溯）
    # ------------------------------------------------------------------
    def notify(self, recall_id: int) -> Recall:
        """按已确认出库反查客户并生成通知单。

        通知数量 = 该客户该批次已购量（不扣退货）。为什么落库而不是每次现算？
        它冻结了"召回发起那一刻"的可退口径：之后客户再买、再退，
        都不改变本次召回每家客户该退多少，对账才有稳定的分母。
        """
        with transaction(self.db):
            recall = self._lock(recall_id)
            ensure_transition(RECALL, recall.status, "NOTIFYING")

            sold = self.notice_repo.sold_qty_by_customer(recall.batch_id)
            now = datetime.now()
            for customer_id, qty in sold:
                if qty <= 0:
                    continue
                self.db.add(
                    RecallNotice(
                        recall_id=recall.id,
                        customer_id=customer_id,
                        notified_qty=qty,
                        notified_at=now,
                        # PENDING：通知已发出，客户尚未确认/退回
                        confirm_status="PENDING",
                    )
                )

            recall.status = "NOTIFYING"

        return self.get_detail(recall_id)

    # ------------------------------------------------------------------
    # 客户退回（只进隔离区冻结）
    # ------------------------------------------------------------------
    def register_return(
        self, recall_id: int, payload: RecallReturnIn, operator_id: int
    ) -> Recall:
        """登记客户退回：货进隔离区冻结，绝不回可售。

        退回量上限是**该客户的通知量**（不是批次总量）：
        召回是按客户找回去的，每家客户的应退量各自独立。
        """
        with transaction(self.db):
            recall = self._lock(recall_id)
            if recall.status not in ("NOTIFYING", "RETURNING"):
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"召回单当前状态 {recall.status}，必须先通知客户后才能登记退回",
                )

            notice = self.notice_repo.get_by_customer_for_update(
                recall.id, payload.customer_id
            )
            if notice is None:
                raise BizError(
                    BizCode.NOT_FOUND,
                    f"客户 id={payload.customer_id} 不在本次召回的通知名单中",
                )

            remaining = notice.notified_qty - notice.returned_qty
            if payload.qty > remaining:
                raise BizError(
                    BizCode.QTY_OVERFLOW,
                    f"本次退回 {payload.qty} 超过可退量 {remaining}"
                    f"（通知 {notice.notified_qty}，已退 {notice.returned_qty}）",
                    data={
                        "notified_qty": str(notice.notified_qty),
                        "returned_qty": str(notice.returned_qty),
                        "remaining": str(remaining),
                    },
                )

            location = self._resolve_quarantine(payload.location_id)

            if recall.status == "NOTIFYING":
                # 第一次退回：通知中 → 退回中
                ensure_transition(RECALL, recall.status, "RETURNING")
                recall.status = "RETURNING"

            batch = self.batch_repo.get_or_404(recall.batch_id, "批次")
            row = self._lock_or_create_row(recall.batch_id, location.id)
            row.qty_on_hand += payload.qty
            row.qty_frozen += payload.qty
            row.version += 1

            self._add_ledger(
                biz_type=_BIZ_RETURN_IN,
                recall_no=recall.recall_no,
                batch_id=recall.batch_id,
                location_id=location.id,
                direction=1,  # 货真的回来了，账面量增加
                qty=payload.qty,
                balance_after=row.qty_on_hand,
                unit_cost=batch.unit_cost,
                operator_id=operator_id,
                # 幂等键带客户：不同客户退到同一个隔离库位不能互相顶掉
                idem_key=(
                    f"RCRET:{recall.recall_no}:{recall.batch_id}:{location.id}"
                    f":C{notice.customer_id}"
                ),
                remark="召回退回入库（冻结待处置）",
            )

            notice.returned_qty += payload.qty
            notice.return_location_id = location.id
            notice.returned_at = datetime.now()
            # 有货退回来，说明联系上客户了
            if notice.confirm_status == "PENDING":
                notice.confirm_status = "CONFIRMED"
            if payload.remark:
                notice.remark = payload.remark

        return self.get_detail(recall_id)

    # ------------------------------------------------------------------
    # 处置
    # ------------------------------------------------------------------
    def dispose(
        self, recall_id: int, payload: RecallDisposeIn, operator_id: int
    ) -> Recall:
        """处置退回的货：销毁/退供应商（账面减少）或解除冻结（仍不可售）。

        处置量上限是"该客户已退回 − 已处置"，允许分次处置（分批销毁是常态），
        DDL 的 ck_rn_disposed 与成对约束保证不会出现"有量没方式/没处置人"。
        """
        with transaction(self.db):
            recall = self._lock(recall_id)
            if recall.status != "RETURNING":
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"召回单当前状态 {recall.status}，没有退回记录可处置",
                )

            notice = self.notice_repo.get_by_customer_for_update(
                recall.id, payload.customer_id
            )
            if notice is None:
                raise BizError(
                    BizCode.NOT_FOUND,
                    f"客户 id={payload.customer_id} 不在本次召回的通知名单中",
                )

            remaining = notice.returned_qty - notice.disposed_qty
            if remaining <= 0:
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    f"客户 id={payload.customer_id} 没有待处置的退回量",
                )
            qty = payload.qty if payload.qty is not None else remaining
            if qty > remaining:
                raise BizError(
                    BizCode.QTY_OVERFLOW,
                    f"本次处置 {qty} 超过待处置量 {remaining}"
                    f"（已退 {notice.returned_qty}，已处置 {notice.disposed_qty}）",
                    data={
                        "returned_qty": str(notice.returned_qty),
                        "disposed_qty": str(notice.disposed_qty),
                        "remaining": str(remaining),
                    },
                )

            if notice.return_location_id is None:
                raise BizError(
                    BizCode.CONSTRAINT_CONFLICT,
                    "通知单缺少退回库位，数据不完整，无法处置",
                )

            batch = self.batch_repo.get_or_404(recall.batch_id, "批次")
            row = self.inv_repo.get_row_for_update(
                recall.batch_id, notice.return_location_id
            )
            if row is None or row.qty_frozen < qty:
                frozen = row.qty_frozen if row is not None else Decimal("0.000")
                raise BizError(
                    BizCode.CONSTRAINT_CONFLICT,
                    f"隔离库位冻结量 {frozen} 不足本次处置数量 {qty}，账实不符",
                )

            if payload.method == "RELEASE":
                # 解除冻结：仍留在隔离库位，只是从冻结转回可售口径的台账；
                # 批次依旧 RECALLED，出库校验依然拒绝，不会因此被卖掉。
                row.qty_frozen -= qty
                row.qty_available += qty
                direction = 0
                remark = "召回处置：解除冻结（批次仍禁止销售）"
            else:
                # 销毁 / 退供应商：货离开我们的库存，账面量与冻结量同时减少
                row.qty_on_hand -= qty
                row.qty_frozen -= qty
                direction = -1
                remark = (
                    "召回处置：监督销毁"
                    if payload.method == "DESTROY"
                    else "召回处置：退回供应商"
                )
            row.version += 1

            self._add_ledger(
                biz_type=_BIZ_DISPOSE,
                recall_no=recall.recall_no,
                batch_id=recall.batch_id,
                location_id=notice.return_location_id,
                direction=direction,
                qty=qty,
                balance_after=row.qty_on_hand,
                unit_cost=batch.unit_cost,
                operator_id=operator_id,
                # 分次处置时用"处置后的累计量"区分流水，保证幂等键唯一
                idem_key=(
                    f"RCDIS:{recall.recall_no}:{recall.batch_id}"
                    f":{notice.return_location_id}:{notice.id}"
                    f":{notice.disposed_qty + qty}"
                ),
                remark=remark,
            )

            notice.disposed_qty += qty
            # 分次处置若方式不同，以最后一次为准（DDL 只存一列）
            notice.dispose_method = payload.method
            notice.disposed_at = datetime.now()
            notice.dispose_operator_id = operator_id
            if payload.remark:
                notice.remark = payload.remark

        return self.get_detail(recall_id)

    # ------------------------------------------------------------------
    # 关闭 / 取消
    # ------------------------------------------------------------------
    def close(self, recall_id: int) -> Recall:
        """关闭召回：所有通知单的退回量都必须已处置完。

        这是 DDL 对账③ 的服务层实现：关闭时不存在"已退回未处置"的通知单。
        否则药品监督销毁记录会缺一段，质量档案无法自证闭环。
        """
        with transaction(self.db):
            recall = self._lock(recall_id)
            ensure_transition(RECALL, recall.status, "CLOSED")

            pending = [
                {
                    "customer_id": notice.customer_id,
                    "returned_qty": str(notice.returned_qty),
                    "disposed_qty": str(notice.disposed_qty),
                }
                for notice in self.notice_repo.list_by_recall(recall.id)
                if notice.returned_qty != notice.disposed_qty
            ]
            if pending:
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    "还有退回量未处置完，不能关闭召回（请先完成销毁/退供应商/解除冻结）",
                    data={"pending": pending},
                )

            recall.status = "CLOSED"
            # 与 ck_recall_closed 配对：关闭必须有时间
            recall.closed_at = datetime.now()

        return self.get_detail(recall_id)

    def cancel(self, recall_id: int) -> Recall:
        """取消召回（仅限 INITIATED）：按冻结流水原样解冻，批次恢复 NORMAL。

        为什么只允许 INITIATED？一旦通知了客户，取消会让客户白退一趟，
        业务上必须走"完成处置后关闭"，而不是把单据抹掉。
        """
        with transaction(self.db):
            recall = self._lock(recall_id)
            ensure_transition(RECALL, recall.status, "CANCELLED")

            batch = self.batch_repo.get_or_404(recall.batch_id, "批次")
            for location_id, qty in self.repo.freeze_groups(recall.recall_no):
                if qty <= 0:
                    continue
                row = self.inv_repo.get_row_for_update(batch.id, location_id)
                if row is None or row.qty_frozen < qty:
                    raise BizError(
                        BizCode.CONSTRAINT_CONFLICT,
                        f"库位 id={location_id} 冻结量不足，无法撤销召回冻结，请先盘点",
                    )
                row.qty_frozen -= qty
                row.qty_available += qty
                row.version += 1
                self._add_ledger(
                    biz_type=_BIZ_FREEZE,
                    recall_no=recall.recall_no,
                    batch_id=batch.id,
                    location_id=location_id,
                    direction=0,
                    qty=qty,
                    balance_after=row.qty_on_hand,
                    unit_cost=batch.unit_cost,
                    operator_id=recall.created_by,
                    idem_key=f"RCFZ:{recall.recall_no}:{batch.id}:{location_id}:CANCEL",
                    remark="撤销召回：解除冻结",
                )

            batch.status = "NORMAL"
            recall.status = "CANCELLED"
            recall.closed_at = datetime.now()

        return self.get_detail(recall_id)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _lock(self, recall_id: int) -> Recall:
        recall = self.repo.get_for_update(recall_id)
        if recall is None:
            raise BizError(BizCode.NOT_FOUND, f"召回单不存在：id={recall_id}")
        return recall

    def _resolve_quarantine(self, location_id: int | None):
        """退回库位：显式传入必须在隔离仓；不传则用隔离仓第一个启用库位。"""
        if location_id is None:
            location = self.location_repo.first_active_quarantine_location()
            if location is None:
                raise BizError(
                    BizCode.NOT_FOUND,
                    "未配置启用中的隔离仓/库位（warehouse.wtype = QUARANTINE）",
                )
            return location

        location = self.location_repo.get_or_404(location_id, "库位")
        if location.status != 1:
            raise BizError(BizCode.STATE_NOT_ALLOWED, f"库位「{location.code}」已停用")
        warehouse = self.warehouse_repo.get_or_404(location.warehouse_id, "仓库")
        if warehouse.wtype != "QUARANTINE":
            raise BizError(
                BizCode.STATE_NOT_ALLOWED,
                f"召回退回必须入隔离仓，库位「{location.code}」属于「{warehouse.name}」"
                f"（{warehouse.wtype}）",
            )
        return location

    def _lock_or_create_row(self, batch_id: int, location_id: int):
        row = self.inv_repo.get_row_for_update(batch_id, location_id)
        if row is None:
            row = self.inv_repo.add_row(batch_id, location_id)
            self.db.flush()
        return row

    def _add_ledger(
        self,
        *,
        biz_type: str,
        recall_no: str,
        batch_id: int,
        location_id: int,
        direction: int,
        qty: Decimal,
        balance_after: Decimal,
        unit_cost: Decimal,
        operator_id: int | None,
        idem_key: str,
        remark: str,
    ) -> None:
        self.db.add(
            StockLedger(
                ledger_no=next_doc_no(self.db, LG_PREFIX),
                biz_type=biz_type,
                biz_no=recall_no,
                biz_item_id=None,  # 召回作用于批次，不针对某条销售明细
                batch_id=batch_id,
                location_id=location_id,
                direction=direction,
                change_qty=qty,
                balance_after=balance_after,
                unit_cost=unit_cost,
                operator_id=operator_id,
                idem_key=idem_key,
                remark=remark,
            )
        )

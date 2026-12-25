"""销售退货与质检裁决服务。

退货是系统里唯一"把货收回来"的动作，最危险的地方在于：
**收回来的不一定能卖**。所以流程被拆成"先冻结、后裁决"两段：

    登记（PENDING_QC）              质检裁决
    账面量 += n                     合格：冻结 → 可售（同一库位内部转移）
    冻结量 += n                     不合格：冻结量搬到隔离库位
    可售量 不动                     两种情况都按原单价冲减应收
    累计退货量 += n（≤ 已发量）

为什么登记时只加冻结、不加可售？
如果登记就直接加可售，那么"退回的临期药"在还没质检的几分钟里就能被下单卖出去，
FEFO 候选、出库校验全都拦不住。可售判定必须等质检结论，这是合规要求。

为什么合格还要卡"剩余效期 > 90 天"？
客户退回来的货，外观合格不代表还能卖：剩余效期不足 90 天的药，
患者买到手就临期了。阈值放在 sys_config.return_restock_min_days（默认 90），
业务调整时改配置，不改代码。

并发与一致性：
- 退货行锁：同一笔退货只能被裁决一次，第二次拿到锁时状态已是 CLOSED；
- 累计退货量的条件更新（`returned_qty + n <= shipped_qty`）：
  校验与写入是同一条语句，两个并发退货不可能把同一批货退两次；
- 库存行锁：加冻结、解冻、搬迁都先 `SELECT ... FOR UPDATE`，
  与出库、入库保持"批次 → 库存行"的加锁顺序，避免死锁。

应收冲减的口径：一张出库单一条应收，退货沿
"销售明细 → 出库明细 → 出库单 → 应收" 找到最近一次出库的应收，
直接减金额（凭证留在 sales_return）。若已收款大于冲减后应收，
说明"公司欠客户钱"——数据库的 ck_ar_received 会拒绝，服务层提前给出
"请走退款/抵扣"的提示，而不是悄悄改成负数。
"""

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.exceptions import BizError
from app.core.numbering import SALES_RETURN as SR_PREFIX
from app.core.numbering import STOCK_LEDGER as LG_PREFIX
from app.core.numbering import next_doc_no
from app.core.response import BizCode
from app.models.inventory import StockLedger
from app.models.masterdata import Location
from app.models.returns import SalesReturn
from app.repositories.base import DEFAULT_PAGE_SIZE
from app.repositories.batch import BatchRepository
from app.repositories.finance import ReceivableRepository
from app.repositories.inventory import InventoryRepository
from app.repositories.masterdata import LocationRepository, WarehouseRepository
from app.repositories.returns import SalesReturnRepository
from app.repositories.sales import SalesOrderItemRepository, SalesOrderRepository
from app.repositories.sys_config import SysConfigRepository
from app.schemas.returns import ReturnInspectIn, SalesReturnCreate
from app.services.state import SALES_RETURN, ensure_transition

# 金额精度与 DDL 一致：DECIMAL(14,2)
_AMOUNT_STEP = Decimal("0.01")
# 配置缺失时的兜底：与 01_user_config.sql 的 return_restock_min_days 一致
_RESTOCK_FALLBACK_DAYS = 90


class SalesReturnService:
    """登记退货、质检裁决（放行/隔离）、冲减应收。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = SalesReturnRepository(db)
        self.so_repo = SalesOrderRepository(db)
        self.so_item_repo = SalesOrderItemRepository(db)
        self.batch_repo = BatchRepository(db)
        self.location_repo = LocationRepository(db)
        self.warehouse_repo = WarehouseRepository(db)
        self.inv_repo = InventoryRepository(db)
        self.rec_repo = ReceivableRepository(db)
        self.sys_config = SysConfigRepository(db)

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
        so_id: int | None = None,
    ):
        filters = []
        if customer_id is not None:
            filters.append(SalesReturn.customer_id == customer_id)
        if so_id is not None:
            filters.append(SalesReturn.so_id == so_id)
        stmt = self.repo.list_stmt(keyword=keyword, status=status, extra_filters=filters)
        return self.repo.paginate(stmt, page, page_size)

    def get_detail(self, return_id: int) -> SalesReturn:
        return self.repo.get_or_404(return_id, "退货单")

    # ------------------------------------------------------------------
    # 登记退货（PENDING_QC）
    # ------------------------------------------------------------------
    def create(self, payload: SalesReturnCreate, operator_id: int) -> SalesReturn:
        """登记一笔退货：货进冻结，可售不动。

        校验顺序是"先业务、后库存"：
        1. 销售明细必须真的发过货（没卖出去的不能退）；
        2. 退货数量不得超过"已发 − 已退"（提示用，最终闸门是条件更新）；
        3. 库位可用、金额自洽；
        4. 然后才动余额、写流水、推累计量。
        任何一步失败整笔回滚——不会出现"冻结加了但累计量没加"的半截账。
        """
        with transaction(self.db):
            so_item = self.so_item_repo.get_or_404(payload.so_item_id, "销售明细")
            if so_item.shipped_qty <= 0:
                raise BizError(
                    BizCode.STATE_NOT_ALLOWED,
                    "该销售明细尚未发货，不能退货（退货只能退已出库的货）",
                )

            remaining = so_item.shipped_qty - so_item.returned_qty
            if payload.qty > remaining:
                raise BizError(
                    BizCode.QTY_OVERFLOW,
                    f"「{so_item.drug_name}」本次退货 {payload.qty}，超过未退量 {remaining}"
                    f"（已发 {so_item.shipped_qty}，已退 {so_item.returned_qty}）",
                    data={
                        "shipped_qty": str(so_item.shipped_qty),
                        "returned_qty": str(so_item.returned_qty),
                        "remaining": str(remaining),
                    },
                )

            so = self.so_repo.get_or_404(so_item.so_id, "销售单")
            batch = self.batch_repo.get_or_404(so_item.batch_id, "批次")

            location = self._resolve_location(payload.location_id, so_item)

            # 金额由服务端算：qty × 原销售单价，保留 2 位（DDL 的 ck_sr_amount 兜底）
            amount = (payload.qty * so_item.unit_price).quantize(
                _AMOUNT_STEP, ROUND_HALF_UP
            )
            return_no = next_doc_no(self.db, SR_PREFIX)

            # ① 只加账面量与冻结量，可售量不动
            row = self._lock_or_create_row(batch.id, location.id)
            row.qty_on_hand += payload.qty
            row.qty_frozen += payload.qty
            row.version += 1

            # ② 累计退货量：条件更新是最终闸门，影响 0 行即超过已发量
            if self.so_item_repo.add_returned_qty(so_item.id, payload.qty) == 0:
                raise BizError(
                    BizCode.QTY_OVERFLOW,
                    f"「{so_item.drug_name}」累计退货量将超过已发货量 {so_item.shipped_qty}，"
                    "请核对后重试",
                )

            # ③ 流水：SALE_RETURN_IN，direction = +1（货真的回到库里，账面量增加）
            self._add_ledger(
                biz_type="SALE_RETURN_IN",
                return_no=return_no,
                so_item_id=so_item.id,
                batch_id=batch.id,
                location_id=location.id,
                direction=1,
                qty=payload.qty,
                balance_after=row.qty_on_hand,
                # 成本取原销售单价：退货入库的价值口径要与冲减的应收一致
                unit_cost=so_item.unit_price,
                operator_id=operator_id,
                idem_key=f"SRIN:{return_no}:{so_item.id}:{location.id}",
                remark="退货待检入库",
            )

            record = SalesReturn(
                return_no=return_no,
                so_id=so.id,
                so_item_id=so_item.id,
                customer_id=so.customer_id,
                batch_id=batch.id,
                location_id=location.id,
                qty=payload.qty,
                unit_price=so_item.unit_price,
                amount=amount,
                reason=payload.reason,
                status="PENDING_QC",
                created_by=operator_id,
            )
            self.db.add(record)

        return record

    # ------------------------------------------------------------------
    # 质检裁决
    # ------------------------------------------------------------------
    def inspect(
        self, return_id: int, payload: ReturnInspectIn, operator_id: int
    ) -> SalesReturn:
        """裁决一笔待检退货：PASS → 回可售，FAIL → 转隔离；两种情况都冲减应收。

        裁决即结案：状态最终落到 CLOSED，qc_result 保留"判了什么"。
        中间态 PASSED / REJECTED 只在事务内出现——保留两步校验，
        是为了让状态机继续作为唯一真相（待检不能直接跳到结案）。
        """
        if payload.qc_result == "FAIL" and not (payload.qc_conclusion or "").strip():
            # 不合格必须给理由：这条要写进质量报表、也可能要答复客户与监管
            raise BizError(BizCode.PARAM_ERROR, "判不合格时必须填写质检说明")

        with transaction(self.db):
            record = self.repo.get_for_update(return_id)
            if record is None:
                raise BizError(BizCode.NOT_FOUND, f"退货单不存在：id={return_id}")

            target = "PASSED" if payload.qc_result == "PASS" else "REJECTED"
            # 重复裁决：已结案的单不再走状态机，直接给幂等命中（3004）。
            # 若交给 ensure_transition，CLOSED→PASSED 会被判成"非法迁移 2002"，
            # 语义上不对——用户只是点了两次，不是要把结案改成合格。
            if record.status == "CLOSED":
                raise BizError(
                    BizCode.DUPLICATE_SUBMIT,
                    f"退货单 {record.return_no} 已裁决并结案，请勿重复操作",
                    data={"qc_result": record.qc_result},
                )
            ensure_transition(SALES_RETURN, record.status, target)

            # 锁批次：裁决期间批次状态可能被召回/入库改成隔离，必须读最新值
            batch = self.batch_repo.get_for_update(record.batch_id)
            if batch is None:
                raise BizError(BizCode.NOT_FOUND, f"批次不存在：id={record.batch_id}")
            location = self.location_repo.get_or_404(record.location_id, "库位")

            if payload.qc_result == "PASS":
                self._release(record, batch, location, operator_id)
            else:
                self._isolate(record, batch, location, operator_id)

            # 无论合格与否，客户的钱都要退（冲减应收）
            self._reduce_receivable(record)

            record.qc_result = payload.qc_result
            record.qc_conclusion = payload.qc_conclusion
            record.qc_operator_id = operator_id
            record.qc_at = datetime.now()
            record.status = target
            # 裁决即结案（两步校验，状态机仍然是唯一真相）
            ensure_transition(SALES_RETURN, record.status, "CLOSED")
            record.status = "CLOSED"

        return record

    # ------------------------------------------------------------------
    # 内部：合格放行
    # ------------------------------------------------------------------
    def _release(
        self, record: SalesReturn, batch, location, operator_id: int
    ) -> None:
        """合格：同一库位内"冻结 → 可售"，账面量不变。

        三个前提缺一不可：
        1. 批次状态 NORMAL（被召回/隔离的批次，退货也不能放行）；
        2. 库位属于主仓（隔离仓里的货放行，等于把隔离区变成销售区）；
        3. 剩余效期 > 90 天（客户退回的临期货不能再卖给下一个客户）。

        因为账面量不变，流水用 direction = 0（内部转移）。
        这是全系统唯一允许 direction=0 的场景：对账时"净额 = 账面量"
        不会被它破坏，因为它本来就不改变账面量。
        """
        if batch.status != "NORMAL":
            raise BizError(
                BizCode.BATCH_NOT_SELLABLE,
                f"批次「{batch.batch_no}」状态为 {batch.status}，退货不能放行回可售",
            )

        warehouse = self.warehouse_repo.get_or_404(location.warehouse_id, "仓库")
        if warehouse.wtype != "MAIN":
            raise BizError(
                BizCode.STATE_NOT_ALLOWED,
                f"退回库位「{location.code}」属于「{warehouse.name}」"
                f"（{warehouse.wtype}），隔离区货物不能直接放行",
            )

        days = (batch.expiry_date - date.today()).days
        min_days = self.sys_config.get_int(
            "return_restock_min_days", _RESTOCK_FALLBACK_DAYS
        )
        if days <= min_days:
            raise BizError(
                BizCode.BATCH_NOT_SELLABLE,
                f"批次「{batch.batch_no}」剩余效期 {days} 天，不足 {min_days} 天，"
                "不能回可售；请判不合格并转隔离",
                data={"days_to_expiry": days, "min_days": min_days},
            )

        row = self._lock_row_for_quality(record)
        row.qty_frozen -= record.qty
        row.qty_available += record.qty
        row.version += 1

        self._add_ledger(
            biz_type="RETURN_RELEASE",
            return_no=record.return_no,
            so_item_id=record.so_item_id,
            batch_id=record.batch_id,
            location_id=record.location_id,
            direction=0,  # 同库位内部转移：账面量不变
            qty=record.qty,
            balance_after=row.qty_on_hand,
            unit_cost=batch.unit_cost,
            operator_id=operator_id,
            idem_key=f"SRREL:{record.return_no}:{record.so_item_id}:{record.location_id}",
            remark="退货质检放行",
        )

    # ------------------------------------------------------------------
    # 内部：不合格隔离
    # ------------------------------------------------------------------
    def _isolate(
        self, record: SalesReturn, batch, location, operator_id: int
    ) -> None:
        """不合格：把这批冻结量从原库位搬到隔离库位。

        为什么用两条 direction = -1 / +1 的流水，而不是一条 direction=0？
        因为换了库位：源库位账面量减少、目标库位账面量增加，
        必须让每个 (批次, 库位) 的"流水净额 = 账面余额"继续成立。
        direction=0 只允许"同一库位内"的搬移（见 _release）。

        批次状态不动：只隔离"这一笔退回来的货"，不去动整批的库存
        （整批召回是 P6 的事，两者不能混）。
        """
        target = self.location_repo.first_active_quarantine_location()
        if target is None:
            raise BizError(
                BizCode.NOT_FOUND,
                "未配置启用中的隔离仓/库位（warehouse.wtype = QUARANTINE）",
            )

        if target.id == location.id:
            # 退货本来就退在隔离区：位置已经对了，不需要搬（也不该记搬移流水）。
            # 仍然校验一次冻结量，保证"账实不符"不会因为位置巧合被漏掉。
            self._lock_row_for_quality(record)
            return

        # 按库位 id 升序锁两行：与出库/入库的升序加锁保持一致，避免死锁
        locked: dict[int, object] = {}
        for location_id in sorted({location.id, target.id}):
            locked[location_id] = self.inv_repo.get_row_for_update(
                record.batch_id, location_id
            )

        source = locked[location.id]
        if source is None or source.qty_frozen < record.qty:
            frozen = source.qty_frozen if source is not None else Decimal("0.000")
            raise BizError(
                BizCode.CONSTRAINT_CONFLICT,
                f"批次 id={record.batch_id} 在库位 id={location.id} 的冻结量 "
                f"{frozen} 不足退货数量 {record.qty}，账实不符，请先盘点",
            )

        source.qty_on_hand -= record.qty
        source.qty_frozen -= record.qty
        source.version += 1
        self._add_ledger(
            biz_type="RETURN_ISOLATE",
            return_no=record.return_no,
            so_item_id=record.so_item_id,
            batch_id=record.batch_id,
            location_id=location.id,
            direction=-1,
            qty=record.qty,
            balance_after=source.qty_on_hand,
            unit_cost=batch.unit_cost,
            operator_id=operator_id,
            idem_key=(
                f"SRISO:{record.return_no}:{record.so_item_id}:{location.id}"
            ),
            remark="不合格退回出库位",
        )

        dest = locked[target.id]
        if dest is None:
            dest = self.inv_repo.add_row(record.batch_id, target.id)
            self.db.flush()
        dest.qty_on_hand += record.qty
        dest.qty_frozen += record.qty
        dest.version += 1
        self._add_ledger(
            biz_type="RETURN_ISOLATE",
            return_no=record.return_no,
            so_item_id=record.so_item_id,
            batch_id=record.batch_id,
            location_id=target.id,
            direction=1,
            qty=record.qty,
            balance_after=dest.qty_on_hand,
            unit_cost=batch.unit_cost,
            operator_id=operator_id,
            idem_key=f"SRISO:{record.return_no}:{record.so_item_id}:{target.id}",
            remark="不合格退回入隔离区",
        )

    # ------------------------------------------------------------------
    # 内部：冲减应收
    # ------------------------------------------------------------------
    def _reduce_receivable(self, record: SalesReturn) -> None:
        """按退货金额冲减原出库单对应的应收。

        沿链路找最近的出库：销售明细 → 出库明细 → 出库单 → 应收。
        三道检查对应三种真实故障：
        1. 找不到出库单：退货数据与发货数据不一致（不该发生）；
        2. 找不到应收：出库单生成时漏了应收（账不完整）；
        3. 已收 > 冲减后应收：客户已付款又退货，公司欠客户钱，必须走退款。
        """
        delivery_id = self.repo.last_delivery_id(record.so_item_id)
        if delivery_id is None:
            raise BizError(
                BizCode.STATE_NOT_ALLOWED,
                f"销售明细 {record.so_item_id} 找不到已确认的出库单，无法冲减应收",
            )

        receivable = self.rec_repo.get_by_source("DELIVERY", delivery_id)
        if receivable is None:
            raise BizError(
                BizCode.NOT_FOUND,
                f"出库单 id={delivery_id} 未生成应收，无法冲减（账不完整）",
            )

        # 锁应收头：冲减与收款并发时，两边必须排队，否则 ck_ar_received 会撞
        receivable = self.rec_repo.get_for_update(receivable.id)
        if receivable is None:
            raise BizError(
                BizCode.NOT_FOUND, f"应收单不存在：id={delivery_id} 对应的应收已被删除"
            )

        new_amount = receivable.amount - record.amount
        if new_amount < 0:
            raise BizError(
                BizCode.PARAM_ERROR,
                f"退货金额 {record.amount} 超过应收余额 {receivable.amount}，"
                "请核对原出库与历史退货",
            )
        if receivable.received_amount > new_amount:
            raise BizError(
                BizCode.STATE_NOT_ALLOWED,
                f"该应收已收款 {receivable.received_amount}，冲减后应收为 {new_amount}，"
                "已收大于应收（公司欠客户钱），请走退款或抵扣流程",
                data={
                    "received_amount": str(receivable.received_amount),
                    "new_amount": str(new_amount),
                },
            )

        receivable.amount = new_amount
        # 状态必须与金额自洽（DDL 的 ck_ar_state）：
        # 一分未收 → UNPAID；收满（且金额 > 0）→ SETTLED；其余 → PARTIAL
        if receivable.received_amount == 0:
            receivable.status = "UNPAID"
        elif receivable.received_amount == new_amount and new_amount > 0:
            receivable.status = "SETTLED"
        else:
            receivable.status = "PARTIAL"

    # ------------------------------------------------------------------
    # 内部：库存与流水小工具
    # ------------------------------------------------------------------
    def _resolve_location(self, location_id: int | None, so_item) -> Location:
        """退货入库库位：显式传入 > 销售明细预指定 > 最近一次拣货库位。

        三个来源依次退化，是为了让"登记退货"这一步尽量不需要人去查库位；
        但最终仍然要求库位必须存在且启用，绝不允许退到一个不存在的地方。
        """
        resolved = location_id or so_item.location_id
        if resolved is None:
            resolved = self.repo.last_delivery_location(so_item.id)
        if resolved is None:
            raise BizError(
                BizCode.PARAM_ERROR, "未指定退货库位，且找不到原发货库位，请显式传入 location_id"
            )
        location = self.location_repo.get_or_404(resolved, "库位")
        if location.status != 1:
            raise BizError(BizCode.STATE_NOT_ALLOWED, f"库位「{location.code}」已停用")
        return location

    def _lock_or_create_row(self, batch_id: int, location_id: int):
        """锁库存行；不存在就建一条全 0 行（该批次在该库位还没有货）。

        与入库同一处理：对不存在的行加锁加不住，但这里是"自己创建自己用"，
        先锁批次不会出现两条并发都建同一行——退货场景下同一批货的并发
        会在批次行锁 + 累计退货量条件更新上串行化。
        """
        row = self.inv_repo.get_row_for_update(batch_id, location_id)
        if row is None:
            row = self.inv_repo.add_row(batch_id, location_id)
            self.db.flush()
        return row

    def _lock_row_for_quality(self, record: SalesReturn):
        """裁决时锁住退货入库库位的库存行，并校验冻结量够不够减。"""
        row = self.inv_repo.get_row_for_update(record.batch_id, record.location_id)
        if row is None or row.qty_frozen < record.qty:
            frozen = row.qty_frozen if row is not None else Decimal("0.000")
            raise BizError(
                BizCode.CONSTRAINT_CONFLICT,
                f"批次 id={record.batch_id} 在库位 id={record.location_id} 的冻结量 "
                f"{frozen} 不足退货数量 {record.qty}，账实不符，请先盘点",
            )
        return row

    def _add_ledger(
        self,
        *,
        biz_type: str,
        return_no: str,
        so_item_id: int,
        batch_id: int,
        location_id: int,
        direction: int,
        qty: Decimal,
        balance_after: Decimal,
        unit_cost: Decimal,
        operator_id: int,
        idem_key: str,
        remark: str,
    ) -> None:
        self.db.add(
            StockLedger(
                ledger_no=next_doc_no(self.db, LG_PREFIX),
                biz_type=biz_type,
                biz_no=return_no,
                biz_item_id=so_item_id,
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

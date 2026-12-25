"""召回的三个"追溯类"查询：谁买过、冻结了多少、这条通知归谁。

召回和前面几个业务域最大的不同：**它的数据来源是历史销售，而不是用户输入**。
用户只说"召回这个批次"，剩下的这三件事必须从既有单据里算出来：

1. `sold_qty_by_customer`：该批次卖给了哪些客户、各卖了多少 → 通知谁、上限多少；
2. `freeze_groups`：这次召回到底冻结了每个库位多少 → 取消时原样解冻；
3. `get_by_customer_for_update`：退回/处置要改哪一条通知单，加锁防并发。

`notified_qty` 用"已出库数量合计"，不扣退货：召回口径是"客户手上可能还有多少"，
客户已经退过的货在 recall_notice.returned_qty 里另有记录，两者不能混。
"""

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.models.inventory import StockLedger
from app.models.recall import Recall, RecallNotice
from app.models.sales import Delivery, DeliveryItem, SalesOrder, SalesOrderItem
from app.repositories.base import BaseRepository


class RecallRepository(BaseRepository):
    model = Recall
    search_columns = (Recall.recall_no,)

    def get_detail(self, recall_id: int) -> Recall | None:
        """详情：带通知单。selectinload 避免 1 + N 次查询。"""
        stmt = (
            select(Recall)
            .where(Recall.id == recall_id)
            .options(selectinload(Recall.notices))
        )
        return self.db.scalar(stmt)

    def get_for_update(self, recall_id: int) -> Recall | None:
        stmt = select(Recall).where(Recall.id == recall_id).with_for_update()
        return self.db.scalar(stmt)

    def active_by_batch(self, batch_id: int) -> Recall | None:
        """该批次是否已有进行中的召回（发起前查重，配合批次行锁串行化）。"""
        stmt = (
            select(Recall)
            .where(
                Recall.batch_id == batch_id,
                Recall.status.in_(("INITIATED", "NOTIFYING", "RETURNING")),
            )
            .limit(1)
        )
        return self.db.scalar(stmt)

    def freeze_groups(self, recall_no: str) -> list[tuple[int, Decimal]]:
        """本次召回在哪些库位冻结了多少（取消召回时按这个原样解冻）。

        只统计 direction = 0 的 RECALL_FREEZE：冻结不改变账面量，
        所以方向固定为 0；取消时写入的"撤销冻结"流水也是 0，
        但取消是终态、只会发生一次，不会重复累加。
        """
        stmt = (
            select(StockLedger.location_id, func.sum(StockLedger.change_qty))
            .where(
                StockLedger.biz_type == "RECALL_FREEZE",
                StockLedger.biz_no == recall_no,
                StockLedger.direction == 0,
            )
            .group_by(StockLedger.location_id)
        )
        return [(row[0], Decimal(row[1] or 0)) for row in self.db.execute(stmt).all()]


class RecallNoticeRepository(BaseRepository):
    model = RecallNotice

    def list_by_recall(self, recall_id: int) -> list[RecallNotice]:
        stmt = (
            select(RecallNotice)
            .where(RecallNotice.recall_id == recall_id)
            .order_by(RecallNotice.id)
        )
        return list(self.db.scalars(stmt).all())

    def get_by_customer_for_update(
        self, recall_id: int, customer_id: int
    ) -> RecallNotice | None:
        """锁一条通知单：退回与处置都会推进累计量，必须排队。"""
        stmt = (
            select(RecallNotice)
            .where(
                RecallNotice.recall_id == recall_id,
                RecallNotice.customer_id == customer_id,
            )
            .with_for_update()
        )
        return self.db.scalar(stmt)

    def sold_qty_by_customer(self, batch_id: int) -> list[tuple[int, Decimal]]:
        """已售追溯：该批次通过"已确认出库"卖给了哪些客户、各多少。

        链路：库存批次 ← 销售明细(batch_id) ← 出库明细 ← 出库单 → 销售单 → 客户。
        只统计 CONFIRMED 出库单：草稿不作数，作废的更不能算。
        """
        stmt = (
            select(
                SalesOrder.customer_id,
                func.sum(DeliveryItem.qty).label("qty"),
            )
            .select_from(DeliveryItem)
            .join(SalesOrderItem, DeliveryItem.so_item_id == SalesOrderItem.id)
            .join(SalesOrder, SalesOrderItem.so_id == SalesOrder.id)
            .join(Delivery, DeliveryItem.delivery_id == Delivery.id)
            .where(
                SalesOrderItem.batch_id == batch_id,
                Delivery.status == "CONFIRMED",
            )
            .group_by(SalesOrder.customer_id)
            .order_by(SalesOrder.customer_id)
        )
        return [(row[0], Decimal(row[1] or 0)) for row in self.db.execute(stmt).all()]

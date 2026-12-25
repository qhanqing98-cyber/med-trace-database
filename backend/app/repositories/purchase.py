"""采购订单的数据访问。

两个特别的方法值得先说清楚，它们都是为并发服务的：

- `get_for_update`：提交/取消这类状态迁移必须串行。
  两个人同时点"提交"，若不锁单头，两笔都读到 DRAFT，都能提交成功，
  状态机就形同虚设。
- `add_arrived_qty`：把"累计量不许超"的校验写进 UPDATE 的 WHERE 里。
  先 SELECT 校验再 UPDATE 在并发下会同时通过校验、各自加一遍；
  条件更新只有一条语句，影响行数为 0 就是"超收"。
"""

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.orm import selectinload

from app.models.purchase import PurchaseOrder, PurchaseOrderItem
from app.repositories.base import BaseRepository


class PurchaseOrderRepository(BaseRepository):
    model = PurchaseOrder
    # 只能按单号搜：搜"供应商名"要 JOIN，列表的搜索框只放单号更直观
    search_columns = (PurchaseOrder.order_no,)

    def get_detail(self, po_id: int) -> PurchaseOrder | None:
        """详情：带明细。

        selectinload 额外发一条 `WHERE po_id IN (...)`，一共 2 条 SQL。
        若改成逐行访问 po.items，一张 10 行明细的单就是 1 + 10 条（N+1）。
        """
        stmt = (
            select(PurchaseOrder)
            .where(PurchaseOrder.id == po_id)
            .options(selectinload(PurchaseOrder.items))
        )
        return self.db.scalar(stmt)

    def get_for_update(self, po_id: int) -> PurchaseOrder | None:
        """锁单头：状态迁移前先拿到排他锁，锁到事务结束。"""
        stmt = select(PurchaseOrder).where(PurchaseOrder.id == po_id).with_for_update()
        return self.db.scalar(stmt)


class PurchaseOrderItemRepository(BaseRepository):
    model = PurchaseOrderItem

    def list_by_po(self, po_id: int) -> Sequence[PurchaseOrderItem]:
        """取一张单的全部明细，按录入顺序（id 升序）返回。

        到货/入库校验"这一行还能不能再收"时要用到全量明细，
        一次取回再在内存里比对，避免循环里逐行查库。
        """
        stmt = select(PurchaseOrderItem).where(PurchaseOrderItem.po_id == po_id).order_by(
            PurchaseOrderItem.id
        )
        return self.db.scalars(stmt).all()

    def get_for_update(self, item_id: int) -> PurchaseOrderItem | None:
        """锁明细行。

        入库确认时要"读当前已到货量 → 判断 → 累加"，不加锁的话
        两个并发确认会读到同一个旧值。条件更新能兜住累计量，
        但同一行被两次同时累加时的先后顺序仍需锁来保证可读性。
        """
        stmt = select(PurchaseOrderItem).where(PurchaseOrderItem.id == item_id).with_for_update()
        return self.db.scalar(stmt)

    def add_arrived_qty(self, item_id: int, qty: Decimal) -> int:
        """推进累计到货量，返回影响行数（0 表示越界）。

        UPDATE purchase_order_item
           SET arrived_qty = arrived_qty + :qty
         WHERE id = :id AND arrived_qty + :qty <= qty

        把上限判断放进 WHERE，校验与写入是同一条原子语句：
        超收时条件不成立，影响行数 0，服务层据此抛 3002。
        另外 DDL 里还有 CHECK (arrived_qty <= qty) 兜底，
        即使这里写错也越不过数据库。参数全部绑定变量，不存在拼接注入。
        """
        stmt = (
            update(PurchaseOrderItem)
            .where(
                PurchaseOrderItem.id == item_id,
                PurchaseOrderItem.arrived_qty + qty <= PurchaseOrderItem.qty,
            )
            .values(arrived_qty=PurchaseOrderItem.arrived_qty + qty)
        )
        return self.db.execute(stmt).rowcount

    def remaining_qty(self, po_id: int) -> Decimal:
        """该单还有多少没到货：Σ(采购量 − 已到货量)。

        用一条聚合 SQL 现算，而不是遍历会话里的明细对象：
        add_arrived_qty 是 Core UPDATE，会话里对象上的 arrived_qty 可能还是旧值，
        拿旧值判断"是否全部到货"会把一张已收完的单误判成 PARTIAL。
        """
        stmt = select(
            func.coalesce(func.sum(PurchaseOrderItem.qty - PurchaseOrderItem.arrived_qty), 0)
        ).where(PurchaseOrderItem.po_id == po_id)
        return Decimal(self.db.scalar(stmt) or 0)

"""销售、出库的数据访问。

这一层承担三件"必须在 SQL 里做才正确"的事：

1. **累计发货量的条件更新**（add_shipped_qty）。与采购的 arrived_qty 同构：
   `SET shipped_qty = shipped_qty + n WHERE shipped_qty + n <= qty`，
   影响行数为 0 就是超发。校验与写入是同一条语句，没有"先读后写"的窗口。

2. **已分配量的现算**（allocated_qty）。本系统没有"库存预留表"，
   占量是用"未发完的销售明细"表达的：状态为 ALLOCATED / PARTIAL 的单据里，
   `qty - shipped_qty` 之和就是已被承诺、还没出库的量。
   候选与提交校验都必须扣掉它，否则两个销售员会把同一批货各卖一遍。

3. **FEFO 候选的读模型**（candidate_stmt）。按批次汇总可售量、扣已分配、
   算出距效期天数，按效期升序——这是"先到期先出"落到 SQL 的样子。
"""

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import selectinload

from app.models.batch import Batch
from app.models.inventory import Inventory
from app.models.masterdata import Drug
from app.models.sales import Delivery, DeliveryItem, SalesOrder, SalesOrderItem
from app.repositories.base import BaseRepository

# 哪些状态的销售单算"已占量"？
# 只有提交过的（ALLOCATED / PARTIAL）才占：NEW 还是草稿，不锁量。
# SHIPPED / CLOSED / CANCELLED 都不再占：货已发完或单已作废。
_ALLOCATING_STATUSES = ("ALLOCATED", "PARTIAL")


class SalesOrderRepository(BaseRepository):
    model = SalesOrder
    # 列表按单号搜：搜"客户名"要 JOIN，销售单列表放单号更直观
    search_columns = (SalesOrder.order_no,)

    def get_detail(self, so_id: int) -> SalesOrder | None:
        """详情：带明细。selectinload 只多发一条 IN 查询，避免 N+1。"""
        stmt = (
            select(SalesOrder)
            .where(SalesOrder.id == so_id)
            .options(selectinload(SalesOrder.items))
        )
        return self.db.scalar(stmt)

    def get_for_update(self, so_id: int) -> SalesOrder | None:
        """锁单头：提交/取消/出库这类状态迁移前必须先拿行锁。"""
        stmt = select(SalesOrder).where(SalesOrder.id == so_id).with_for_update()
        return self.db.scalar(stmt)

    def candidate_stmt(self, drug_id: int) -> Select:
        """FEFO 候选读模型：某药品的可售批次（跨库位汇总）。

        三段拼起来看：
        - 主查询：batch JOIN drug JOIN inventory，按批次汇总可售量；
        - 子查询 alloc：各批次"已分配未发货"的量；
        - 过滤：可售 > 0、批次 NORMAL、未过期（当天仍可售）。

        为什么已分配量用一个子查询而不是 JOIN 后 SUM？
        直接 JOIN 会让 inventory 的每一行与销售明细的每一行组合（笛卡尔积），
        可售量与分配量互相放大。分开聚合再按批次对齐，两个数才是各自的真值。
        """
        alloc = (
            select(
                SalesOrderItem.batch_id.label("batch_id"),
                func.coalesce(
                    func.sum(SalesOrderItem.qty - SalesOrderItem.shipped_qty), 0
                ).label("allocated"),
            )
            .join(SalesOrder, SalesOrderItem.so_id == SalesOrder.id)
            .where(SalesOrder.status.in_(_ALLOCATING_STATUSES))
            .group_by(SalesOrderItem.batch_id)
            .subquery()
        )

        stmt = (
            select(
                Batch.id.label("batch_id"),
                Batch.batch_no.label("batch_no"),
                Batch.expiry_date.label("expiry_date"),
                Batch.unit_cost.label("unit_cost"),
                Drug.id.label("drug_id"),
                Drug.code.label("drug_code"),
                Drug.generic_name.label("drug_name"),
                Drug.spec.label("spec"),
                Drug.base_unit.label("base_unit"),
                func.sum(Inventory.qty_available).label("qty_available"),
                # 没有未发完的订单引用该批次时，左连接会给出 NULL，统一补 0
                func.coalesce(alloc.c.allocated, 0).label("qty_allocated"),
                # 距效期天数用数据库的 CURDATE()：全系统"今天"只有一个答案
                func.datediff(Batch.expiry_date, func.curdate()).label("days_to_expiry"),
            )
            .join(Drug, Batch.drug_id == Drug.id)
            .join(Inventory, Inventory.batch_id == Batch.id)
            .outerjoin(alloc, alloc.c.batch_id == Batch.id)
            .where(
                Batch.drug_id == drug_id,
                # 可售判定：批次正常 + 当天未过期（expiry_date 当天仍可售）
                Batch.status == "NORMAL",
                Batch.expiry_date >= func.curdate(),
                Inventory.qty_available > 0,
            )
            .group_by(Batch.id, Drug.id)
            # 先到期先出：临期批次排前面，仓管照着顺序拣货就是 FEFO
            .order_by(Batch.expiry_date.asc(), Batch.id.asc())
        )
        return stmt


class SalesOrderItemRepository(BaseRepository):
    model = SalesOrderItem

    def list_by_so(self, so_id: int) -> Sequence[SalesOrderItem]:
        """取一张单的全部明细（按录入顺序），避免循环里逐行查库。"""
        stmt = (
            select(SalesOrderItem)
            .where(SalesOrderItem.so_id == so_id)
            .order_by(SalesOrderItem.id)
        )
        return self.db.scalars(stmt).all()

    def get_for_update(self, item_id: int) -> SalesOrderItem | None:
        """锁明细行：出库确认时要读已发量并推进，锁住同一行避免并发读旧值。"""
        stmt = (
            select(SalesOrderItem)
            .where(SalesOrderItem.id == item_id)
            .with_for_update()
        )
        return self.db.scalar(stmt)

    def add_shipped_qty(self, item_id: int, qty: Decimal) -> int:
        """推进累计发货量，返回影响行数（0 表示越界/超发）。

        UPDATE sales_order_item
           SET shipped_qty = shipped_qty + :qty
         WHERE id = :id AND shipped_qty + :qty <= qty

        上限判断放在 WHERE 里，校验与写入是同一条原子语句；
        DDL 的 ck_soi_shipped 再兜一层，即使这里写错也越不过数据库。
        """
        stmt = (
            update(SalesOrderItem)
            .where(
                SalesOrderItem.id == item_id,
                SalesOrderItem.shipped_qty + qty <= SalesOrderItem.qty,
            )
            .values(shipped_qty=SalesOrderItem.shipped_qty + qty)
        )
        return self.db.execute(stmt).rowcount

    def remaining_qty(self, so_id: int) -> Decimal:
        """该单还有多少没发：Σ(销售数量 − 已发量)。

        用聚合 SQL 现算，不读会话里的明细对象：
        add_shipped_qty 是 Core UPDATE，对象上的 shipped_qty 可能还是旧值，
        拿旧值判断"是否全部发完"会把一张已发完的单误标成 PARTIAL。
        """
        stmt = select(
            func.coalesce(
                func.sum(SalesOrderItem.qty - SalesOrderItem.shipped_qty), 0
            )
        ).where(SalesOrderItem.so_id == so_id)
        return Decimal(self.db.scalar(stmt) or 0)

    def available_qty(self, batch_id: int) -> Decimal:
        """该批次跨库位的可售量合计。

        分配校验按**批次总量**做，不按库位：下单时还不知道从哪个库位拣；
        真正按库位精确扣减发生在出库确认（那时才有行锁与 3001 校验）。
        """
        stmt = select(func.coalesce(func.sum(Inventory.qty_available), 0)).where(
            Inventory.batch_id == batch_id
        )
        return Decimal(self.db.scalar(stmt) or 0)

    def allocated_qty(self, batch_id: int, exclude_so_id: int | None = None) -> Decimal:
        """该批次已被其它未发完的销售单占用的量。

        exclude_so_id 用于"提交时重算"：本单自己的明细当然不能算作占用，
        否则第二次提交会把自己的量也算进去，越提交越"不够"。
        """
        stmt = (
            select(
                func.coalesce(
                    func.sum(SalesOrderItem.qty - SalesOrderItem.shipped_qty), 0
                )
            )
            .join(SalesOrder, SalesOrderItem.so_id == SalesOrder.id)
            .where(
                SalesOrderItem.batch_id == batch_id,
                SalesOrder.status.in_(_ALLOCATING_STATUSES),
            )
        )
        if exclude_so_id is not None:
            stmt = stmt.where(SalesOrder.id != exclude_so_id)
        return Decimal(self.db.scalar(stmt) or 0)


class DeliveryRepository(BaseRepository):
    model = Delivery
    search_columns = (Delivery.delivery_no,)

    def get_detail(self, delivery_id: int) -> Delivery | None:
        stmt = (
            select(Delivery)
            .where(Delivery.id == delivery_id)
            .options(selectinload(Delivery.items))
        )
        return self.db.scalar(stmt)

    def get_for_update(self, delivery_id: int) -> Delivery | None:
        """锁出库单：同一张单只能确认一次，第二个人拿到锁时状态已是 CONFIRMED。"""
        stmt = select(Delivery).where(Delivery.id == delivery_id).with_for_update()
        return self.db.scalar(stmt)


class DeliveryItemRepository(BaseRepository):
    model = DeliveryItem

    def list_by_delivery(self, delivery_id: int) -> Sequence[DeliveryItem]:
        stmt = (
            select(DeliveryItem)
            .where(DeliveryItem.delivery_id == delivery_id)
            .order_by(DeliveryItem.id)
        )
        return self.db.scalars(stmt).all()

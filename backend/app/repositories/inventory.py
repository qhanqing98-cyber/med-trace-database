"""库存余额与流水的数据访问。

这一层有两条不能破的线：

1. **余额行必须加锁再用**。`get_row_for_update` 发的是 `SELECT ... FOR UPDATE`，
   拿到的是行锁而不是快照：P4 的出库扣减靠它把"读余额 → 判断够不够 → 扣减"
   变成串行操作。P3 的入库也要用它，否则并发入库会读同一个旧余额、
   互相覆盖，最后账上只多了一份货。

2. **台账查询是读模型**。`stock_stmt` JOIN 药品/批次/仓库/库位，把 id 换成人看得懂
   的名称，并算好距效期天数。它只用于展示，不对应任何一张表，
   也绝不允许反向写回——余额只能由 service 在同一事务里改 inventory + 写流水。

`inventory` 的行可能不存在（首次入库）。对不存在的行加锁加不住，
所以并发安全靠 service 先锁批次行（见 BatchRepository.get_for_update），
这里只负责"有则锁、无则建"的两个动作。
"""

from collections.abc import Sequence

from sqlalchemy import Select, func, select

from app.models.batch import Batch
from app.models.inventory import Inventory, StockLedger
from app.models.masterdata import Drug, Location, Warehouse
from app.repositories.base import BaseRepository, prefix_pattern


class InventoryRepository(BaseRepository):
    model = Inventory

    def get_row(self, batch_id: int, location_id: int) -> Inventory | None:
        """按 (批次, 库位) 取余额行。走唯一键 uk_inv_batch_loc。"""
        stmt = select(Inventory).where(
            Inventory.batch_id == batch_id, Inventory.location_id == location_id
        )
        return self.db.scalar(stmt)

    def get_row_for_update(self, batch_id: int, location_id: int) -> Inventory | None:
        """加行锁取余额行，锁持有到事务提交。

        为什么用行锁而不是乐观锁版本号？扣减要读改同一行，
        行锁在数据库里就把并发排好了队，出错时整单回滚；
        版本号方案需要应用层写重试循环，代码更长、更难讲清。
        """
        stmt = (
            select(Inventory)
            .where(Inventory.batch_id == batch_id, Inventory.location_id == location_id)
            .with_for_update()
        )
        return self.db.scalar(stmt)

    def lock_batch_rows(self, batch_id: int) -> list[Inventory]:
        """按库位升序锁住某批次的全部库存行（召回冻结时用）。

        召回冻结要遍历该批次所有库位，把可售转冻结。先按 location_id 升序
        一次性加锁，再统一修改：与出库/退货的加锁顺序一致，避免死锁。
        返回的是行对象，调用方直接在对象上改数量即可。
        """
        stmt = (
            select(Inventory)
            .where(Inventory.batch_id == batch_id)
            .order_by(Inventory.location_id)
            .with_for_update()
        )
        return list(self.db.scalars(stmt).all())

    def add_row(self, batch_id: int, location_id: int) -> Inventory:
        """新建一条全 0 的余额行（首次入库时用），由调用方 flush 拿 id。

        三个数量列默认 0，DDL 里的 CHECK (账面 = 可售 + 冻结) 从 0 开始就成立。
        """
        row = Inventory(batch_id=batch_id, location_id=location_id)
        self.db.add(row)
        return row

    def stock_stmt(
        self,
        *,
        keyword: str | None = None,
        drug_id: int | None = None,
        warehouse_id: int | None = None,
        batch_id: int | None = None,
        exclude_empty: bool = True,
    ) -> Select:
        """库存台账查询（读模型）：余额 + 药品/批次/仓库/库位名称 + 距效期天数。

        为什么排序按 expiry_date 升序？台账是给仓管看的"先处理谁"，
        临期/过期批次排最前面才有意义；按 id 倒序只会把最新入库的货顶上来。

        days_to_expiry 用数据库的 CURDATE() 算，不取应用服务器时间：
        同一个系统里"今天"只能有一个答案。返回负数表示已过期
        （0 表示当天到期，按业务口径当天仍可售）。
        """
        stmt = (
            select(
                Batch.id.label("batch_id"),
                Drug.id.label("drug_id"),
                Drug.code.label("drug_code"),
                Drug.generic_name.label("drug_name"),
                Drug.spec.label("spec"),
                Batch.batch_no.label("batch_no"),
                Batch.production_date.label("production_date"),
                Batch.expiry_date.label("expiry_date"),
                Batch.status.label("batch_status"),
                Warehouse.id.label("warehouse_id"),
                Warehouse.name.label("warehouse_name"),
                Location.id.label("location_id"),
                Location.code.label("location_code"),
                Inventory.qty_on_hand.label("qty_on_hand"),
                Inventory.qty_available.label("qty_available"),
                Inventory.qty_frozen.label("qty_frozen"),
                func.datediff(Batch.expiry_date, func.curdate()).label("days_to_expiry"),
            )
            # 以 Inventory 为驱动表：库存行才是"有哪些货"的事实
            .join(Batch, Inventory.batch_id == Batch.id)
            .join(Drug, Batch.drug_id == Drug.id)
            .join(Location, Inventory.location_id == Location.id)
            .join(Warehouse, Location.warehouse_id == Warehouse.id)
            .order_by(Batch.expiry_date.asc(), Batch.id.asc())
        )

        if exclude_empty:
            # 出空的余额行（曾经有货、已发完/处置完）不占台账版面
            stmt = stmt.where(Inventory.qty_on_hand > 0)
        if drug_id is not None:
            stmt = stmt.where(Batch.drug_id == drug_id)
        if warehouse_id is not None:
            stmt = stmt.where(Location.warehouse_id == warehouse_id)
        if batch_id is not None:
            stmt = stmt.where(Inventory.batch_id == batch_id)

        if keyword:
            # 前缀匹配走索引：药品编码、通用名、批号三列任一命中
            pattern = prefix_pattern(keyword)
            stmt = stmt.where(
                Drug.code.like(pattern, escape="\\")
                | Drug.generic_name.like(pattern, escape="\\")
                | Batch.batch_no.like(pattern, escape="\\")
            )

        return stmt


class StockLedgerRepository(BaseRepository):
    """库存流水：只追加。除查询外不提供任何 update / delete 方法。

    这不是疏漏，而是设计：流水是账的原始凭证，能改就等于没有账。
    写入口只有一个——service 在库存变动的同一个事务里 add 一行。
    """

    model = StockLedger
    search_columns = (StockLedger.ledger_no,)

    def get_by_idem_key(self, idem_key: str) -> StockLedger | None:
        """按幂等键查流水。

        重复提交时用它把"首次执行的结果"找回来返回给用户（3004），
        而不是让数据库抛 1062 让人以为是故障。
        """
        stmt = select(StockLedger).where(StockLedger.idem_key == idem_key)
        return self.db.scalar(stmt)

    def list_by_biz(self, biz_type: str, biz_no: str) -> Sequence[StockLedger]:
        """取某张来源单据产生的全部流水，用于对账与排查。"""
        stmt = (
            select(StockLedger)
            .where(StockLedger.biz_type == biz_type, StockLedger.biz_no == biz_no)
            .order_by(StockLedger.id)
        )
        return self.db.scalars(stmt).all()

"""批次（batch）的数据访问。

批次这一层要解决两个并发问题，都在这里而不是 service 里处理：

1. **同一批号不能建两条**：(drug_id, batch_no) 有唯一键，但"先查不存在再插入"
   在并发下会双插。这里的 get_or_create 用 SAVEPOINT（嵌套事务）包住 INSERT，
   撞唯一键时只回滚这一条插入，再读回对方建好的那条——外层事务不受影响。

2. **同一批次的库存变动要串行**：库存行可能还不存在（首次入库要建行），
   对不存在的行加锁是加不住的。批次行一定存在，所以用它当互斥点：
   先 SELECT ... FOR UPDATE 锁批次，再动该批次的库存。
"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.batch import Batch
from app.repositories.base import BaseRepository


class BatchRepository(BaseRepository):
    model = Batch

    def get_by_drug_and_no(self, drug_id: int, batch_no: str) -> Batch | None:
        """按 (药品, 批号) 查批次。命中唯一索引 uk_batch_drug_no，是等值查询。

        注意查询条件必须带 drug_id：批号是厂家自己的编号，不同药品撞号很正常。
        """
        stmt = select(Batch).where(Batch.drug_id == drug_id, Batch.batch_no == batch_no)
        return self.db.scalar(stmt)

    def list_by_ids(self, ids: Sequence[int]) -> dict[int, Batch]:
        """批量按 id 取批次，返回 id → 批次。

        销售下单与出库确认都要"一次取回所有涉及批次"：
        逐行 get 在 20 行明细时就是 20 次往返，而批次是只读快照，合并成一条 IN 即可。
        """
        if not ids:
            return {}
        stmt = select(Batch).where(Batch.id.in_(set(ids)))
        return {batch.id: batch for batch in self.db.scalars(stmt)}

    def get_for_update(self, batch_id: int) -> Batch | None:
        """锁住批次行（SELECT ... FOR UPDATE），锁持有到事务提交。

        用它做"批次级互斥"：同一批次的入库、冻结、召回在这里排队，
        后面再动 inventory 就不会出现两条并发的"建库存行"互相撞唯一键。
        """
        stmt = select(Batch).where(Batch.id == batch_id).with_for_update()
        return self.db.scalar(stmt)

    def get_or_create(
        self,
        *,
        drug_id: int,
        batch_no: str,
        production_date: date,
        expiry_date: date,
        supplier_id: int,
        unit_cost: Decimal,
    ) -> Batch:
        """按批号取批次，没有就新建，返回批次对象。

        并发场景：两个仓管同时验收入库同一批号。
        两边都查不到 → 都尝试插入 → 后插入的那条撞 uk_batch_drug_no（1062）。
        若直接让它抛出去，用户看到的是"数据已存在"这种莫名其妙的提示；
        所以用 SAVEPOINT 把这**一条 INSERT** 回滚掉，再读回对方建好的批次。

        为什么 InnoDB 下"撞键后再查"一定查得到？
        重复键检查会等对方事务提交/回滚：能撞上说明对方已提交，所以读得到。
        """
        existing = self.get_by_drug_and_no(drug_id, batch_no)
        if existing is not None:
            # 批次成本在首次入库时定死，后续同批号入库不再改成本
            return existing

        try:
            with self.db.begin_nested():  # SAVEPOINT：只回滚这一段
                batch = Batch(
                    drug_id=drug_id,
                    batch_no=batch_no,
                    production_date=production_date,
                    expiry_date=expiry_date,
                    supplier_id=supplier_id,
                    unit_cost=unit_cost,
                )
                self.db.add(batch)
        except IntegrityError:
            existing = self.get_by_drug_and_no(drug_id, batch_no)
            if existing is None:
                # 不是"并发重复"导致的冲突（比如外键不存在），原样抛给全局处理器
                raise
            return existing

        return batch

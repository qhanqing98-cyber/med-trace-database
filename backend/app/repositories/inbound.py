"""到货与入库的数据访问。

这一层的共同点是**状态门**：到货只能验收一次，入库单只能确认一次。
所以两张表都提供 `get_for_update`——先把单据行锁住，再判断状态、再改状态，
并发下的第二个人会等在锁上，拿到锁时状态已经不是 PENDING/DRAFT，
于是被 2002 正常拒掉，而不是重复验收、重复入库。
"""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.inbound import Arrival, Inbound
from app.repositories.base import BaseRepository


class ArrivalRepository(BaseRepository):
    model = Arrival
    search_columns = (Arrival.arrival_no,)

    def get_for_update(self, arrival_id: int) -> Arrival | None:
        """锁到货单：验收（PENDING → INSPECTED）必须串行。"""
        stmt = select(Arrival).where(Arrival.id == arrival_id).with_for_update()
        return self.db.scalar(stmt)


class InboundRepository(BaseRepository):
    model = Inbound
    search_columns = (Inbound.inbound_no,)

    def get_detail(self, inbound_id: int) -> Inbound | None:
        """详情：带明细（selectinload，2 条 SQL，避免 N+1）。"""
        stmt = (
            select(Inbound)
            .where(Inbound.id == inbound_id)
            .options(selectinload(Inbound.items))
        )
        return self.db.scalar(stmt)

    def get_for_update(self, inbound_id: int) -> Inbound | None:
        """锁入库单：确认（DRAFT → CONFIRMED）必须串行，防止同一张单入两次库。"""
        stmt = select(Inbound).where(Inbound.id == inbound_id).with_for_update()
        return self.db.scalar(stmt)

    def list_by_arrival(self, arrival_id: int) -> Sequence[Inbound]:
        """取某次到货产生的所有入库单。

        一次到货可能拆成多张入库单（部分合格、分批放行），
        做"这个到货验收完了吗"的判断时需要看全量。
        """
        stmt = select(Inbound).where(Inbound.arrival_id == arrival_id).order_by(Inbound.id)
        return self.db.scalars(stmt).all()

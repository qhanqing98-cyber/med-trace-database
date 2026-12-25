"""退货单的数据访问。

三个方法回答的都是"这笔退货该挂在哪里"：

- `get_for_update`：质检裁决前锁住退货行，同一笔退货只能被裁决一次；
- `last_delivery_location`：没传库位时，退回哪一次拣货的库位（默认值）；
- `last_delivery_id`：冲减哪一条应收——沿着
  "退货明细 → 出库明细 → 出库单 → 应收" 找回去。

为什么冲减取"最近一次出库"而不是"全部出库"？
应收是按出库单生成的，一张出库单一条应收。同一销售明细可能分多次发货，
退货时按最近的出库单冲减最直观（也是本次退货最可能对应的那一批发货）。
如果业务上要求按批次/时间精确匹配，就需要在退货时让用户指出原出库单——
那是更大的模型改动，本设计不做。
"""

from sqlalchemy import select

from app.models.returns import SalesReturn
from app.models.sales import Delivery, DeliveryItem
from app.repositories.base import BaseRepository


class SalesReturnRepository(BaseRepository):
    model = SalesReturn
    search_columns = (SalesReturn.return_no,)

    def get_for_update(self, return_id: int) -> SalesReturn | None:
        stmt = (
            select(SalesReturn).where(SalesReturn.id == return_id).with_for_update()
        )
        return self.db.scalar(stmt)

    def last_delivery_id(self, so_item_id: int) -> int | None:
        """该销售明细最近一次"已确认"出库单的 id。"""
        stmt = (
            select(Delivery.id)
            .join(DeliveryItem, DeliveryItem.delivery_id == Delivery.id)
            .where(
                DeliveryItem.so_item_id == so_item_id,
                Delivery.status == "CONFIRMED",
            )
            .order_by(Delivery.id.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)

    def last_delivery_location(self, so_item_id: int) -> int | None:
        """该销售明细最近一次实际拣货的库位（退货默认退回这里）。"""
        stmt = (
            select(DeliveryItem.location_id)
            .join(Delivery, DeliveryItem.delivery_id == Delivery.id)
            .where(
                DeliveryItem.so_item_id == so_item_id,
                Delivery.status == "CONFIRMED",
            )
            .order_by(Delivery.id.desc(), DeliveryItem.id.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)

"""主数据仓储：唯一性预检 + 列表查询 + 药品包装维护。

为什么要在仓储里提供 get_by_code？
虽然数据库有唯一键兜底（冲突会抛 1062 → 4001），但"先查再插"能给出
更具体的话术："供应商编码 SUP001 已存在"，而不是"数据已存在，违反唯一约束"。
查重只是友好提示，真正的防重仍然靠数据库唯一键——两个人同时提交同一个编码时，
查重都会通过，只有唯一键能拦住后一个。
"""

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from app.models.masterdata import Customer, Drug, DrugPack, Location, Supplier, Warehouse
from app.repositories.base import BaseRepository


class SupplierRepository(BaseRepository):
    model = Supplier
    # 关键字可匹配编码或名称：报告里查"华北"或"SUP00"都能命中
    search_columns = (Supplier.code, Supplier.name)

    def get_by_code(self, code: str) -> Supplier | None:
        return self.db.scalar(select(Supplier).where(Supplier.code == code))


class CustomerRepository(BaseRepository):
    model = Customer
    search_columns = (Customer.code, Customer.name)

    def get_by_code(self, code: str) -> Customer | None:
        return self.db.scalar(select(Customer).where(Customer.code == code))


class DrugRepository(BaseRepository):
    model = Drug
    # 药品多给两列：医生/库管通常按通用名或厂家找药，商品名（如"芬必得"）也要能搜到
    search_columns = (Drug.code, Drug.generic_name, Drug.trade_name, Drug.manufacturer)

    def get_by_code(self, code: str) -> Drug | None:
        return self.db.scalar(select(Drug).where(Drug.code == code))

    def get_detail(self, drug_id: int) -> Drug | None:
        """详情：带包装明细。

        selectinload 会额外发一条 `WHERE drug_id IN (...)` 把包装一次性取回，
        总共 2 条 SQL。如果改成逐条访问 drug.packs，就是 1 + N 条。
        这是"详情返回明细"的标准写法。
        """
        stmt = select(Drug).where(Drug.id == drug_id).options(selectinload(Drug.packs))
        return self.db.scalar(stmt)

    def list_with_packs(self, ids: Sequence[int]) -> dict[int, Drug]:
        """批量取药品（含包装），返回 id → 药品 的字典。

        为什么批量：下单时明细可能有几十行，每行都 get_detail 就是几十次往返；
        一次 `IN (...)` 把药品和包装都取回来，无论多少行都只发 2 条 SQL。
        调用方拿到字典后按 drug_id 取，不需要再查库。
        """
        if not ids:
            return {}
        stmt = select(Drug).where(Drug.id.in_(set(ids))).options(selectinload(Drug.packs))
        return {drug.id: drug for drug in self.db.scalars(stmt)}

    def list_by_ids(self, ids: Sequence[int]) -> dict[int, Drug]:
        """批量按 id 取药品（不含包装），返回 id → 药品 的字典。

        销售下单只要药品的名称/规格/单位快照，不需要包装换算，
        所以不套 `list_with_packs`：少一次包装查询，也不会带回无关数据。
        """
        if not ids:
            return {}
        stmt = select(Drug).where(Drug.id.in_(set(ids)))
        return {drug.id: drug for drug in self.db.scalars(stmt)}

    def replace_packs(self, drug_id: int, packs: Sequence[DrugPack]) -> None:
        """整体替换某药品的包装列表。

        为什么不逐条 diff？包装是一组换算关系，
        中间状态（比如删掉"盒=1"还没插回新的）会让库存换算失效；
        先全删再全插，在一次事务里完成，要么全对要么全不动。

        注意先 delete 再 add：同一事务里 DELETE 会先于 INSERT 执行（SQLAlchemy
        会把增删改按依赖顺序排列），不会撞上 uk_pack_drug_unit 唯一键。
        """
        self.db.execute(delete(DrugPack).where(DrugPack.drug_id == drug_id))
        for pack in packs:
            pack.drug_id = drug_id
            self.db.add(pack)
        # flush 把 SQL 发出去但**不提交**，这样后面还能读到新包装的 id；
        # 提交由 service 层统一控制
        self.db.flush()


class WarehouseRepository(BaseRepository):
    model = Warehouse
    search_columns = (Warehouse.code, Warehouse.name)

    def get_by_code(self, code: str) -> Warehouse | None:
        return self.db.scalar(select(Warehouse).where(Warehouse.code == code))


class LocationRepository(BaseRepository):
    model = Location
    search_columns = (Location.code, Location.name)

    def get_by_code(self, warehouse_id: int, code: str) -> Location | None:
        """库位编码只在**同一仓库内**唯一（uk_location_code 是 warehouse_id + code）。

        所以查重必须带仓库 id，只按 code 查会误判成"重复"。
        """
        stmt = select(Location).where(Location.warehouse_id == warehouse_id, Location.code == code)
        return self.db.scalar(stmt)

    def first_active_quarantine_location(self) -> Location | None:
        """取隔离仓里第一个启用库位（退货判不合格时的默认去向）。

        仓库用 `wtype` 区分用途（MAIN / RETURN / QUARANTINE），库位没有类型字段，
        所以"隔离区"= 隔离仓下的启用库位。按 id 升序取第一个，
        保证同一批数据每次得到同一个答案（可复现），也方便演示时预期结果。
        """
        stmt = (
            select(Location)
            .join(Warehouse, Location.warehouse_id == Warehouse.id)
            .where(
                Warehouse.wtype == "QUARANTINE",
                Warehouse.status == 1,
                Location.status == 1,
            )
            .order_by(Location.id)
            .limit(1)
        )
        return self.db.scalar(stmt)

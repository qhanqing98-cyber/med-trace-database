# 03 逻辑结构设计

## 1. 关系模式

主键加下划线，外键标注 `→`，唯一键标注 `UK`。全部关系均为 3NF：非主属性完全依赖主键、无传递依赖；价格/名称等历史语义以"单据行快照"实现，而非冗余在明细中传递。

### 1.1 主数据

```
sys_user(id, username UK, password_hash, real_name, role_code, status, created_at, updated_at)
sys_config(id, config_key UK, config_value, remark, updated_at)
supplier(id, code UK, name, contact, phone, address, status, created_at)
customer(id, code UK, name, contact, phone, address, settle_type, status, created_at)
drug(id, code UK, generic_name, trade_name, spec, dosage_form, manufacturer,
     base_unit, storage_condition, is_prescription, status, created_at, updated_at)
drug_pack(id, drug_id → drug, pack_unit, factor, is_purchase_default)  UK(drug_id, pack_unit)
warehouse(id, code UK, name, wtype, status)
location(id, warehouse_id → warehouse, code, name, status)              UK(warehouse_id, code)
```

### 1.2 采购与入库

```
batch(id, drug_id → drug, batch_no, production_date, expiry_date, supplier_id → supplier,
      unit_cost, status, first_inbound_at, created_at)                  UK(drug_id, batch_no)

purchase_order(id, order_no UK, supplier_id → supplier, status, total_amount,
               remark, created_by → sys_user, created_at, updated_at)
purchase_order_item(id, po_id → purchase_order, drug_id → drug, drug_name, drug_spec, base_unit,
                    pack_unit, factor, qty, unit_price, unit_cost, amount,
                    arrived_qty, remark)          -- qty/arrived_qty 均以基本单位计
                    CHECK(arrived_qty >= 0 AND arrived_qty <= qty)

arrival(id, arrival_no UK, po_id → purchase_order, arrived_at, status, created_by, remark)
inbound(id, inbound_no UK, arrival_id → arrival, warehouse_id → warehouse, status,
        created_by, confirmed_by → sys_user, confirmed_at, remark)
inbound_item(id, inbound_id → inbound, po_item_id → purchase_order_item, batch_id → batch,
             location_id → location, qty, unit_cost, qc_result, remark)
```

### 1.3 库存

```
inventory(id, batch_id → batch, location_id → location,
          qty_on_hand, qty_available, qty_frozen, version, updated_at)
          UK(batch_id, location_id)；CHECK(qty_available >= 0)；
          CHECK(qty_on_hand = qty_available + qty_frozen)

stock_ledger(id, ledger_no UK, biz_type, biz_no, biz_item_id, batch_id → batch,
             location_id → location, direction, change_qty, balance_after,
             unit_cost, operator_id → sys_user, idem_key UK, remark, created_at)

stock_adjust(id, adjust_no UK, batch_id → batch, location_id → location, adjust_qty,
             reason, status, created_by → sys_user, confirmed_by → sys_user, created_at)
```

`biz_type ∈ {PURCHASE_IN, SALE_OUT, SALE_RETURN_IN, RETURN_RELEASE, RETURN_ISOLATE, RECALL_FREEZE, RECALL_RETURN_IN, RECALL_DISPOSE, ADJUST, EXPIRE}`，`direction ∈ {1, -1}`，`change_qty > 0`。

### 1.4 销售与退货

```
sales_order(id, order_no UK, customer_id → customer, status, total_amount,
            remark, created_by → sys_user, created_at, updated_at)
sales_order_item(id, so_id → sales_order, drug_id → drug, batch_id → batch,
                 location_id → location, drug_name, drug_spec, base_unit,
                 qty, unit_price, amount, shipped_qty, returned_qty)
                 CHECK(shipped_qty <= qty)；CHECK(returned_qty <= shipped_qty)

delivery(id, delivery_no UK, so_id → sales_order, status, operator_id → sys_user,
         shipped_at, remark)
delivery_item(id, delivery_id → delivery, so_item_id → sales_order_item,
              batch_id → batch, location_id → location, qty, unit_cost)

sales_return(id, return_no UK, so_id → sales_order, so_item_id → sales_order_item,
             customer_id → customer, batch_id → batch, location_id → location,
             qty, unit_price, amount, reason, status, created_by → sys_user, created_at)
return_inspection(id, return_id → sales_return UK, inspector_id → sys_user,
                  result, conclusion, inspected_at)
```

### 1.5 召回与财务

```
recall(id, recall_no UK, batch_id → batch, reason, level, status,
       created_by → sys_user, created_at, closed_at)
recall_notice(id, recall_id → recall, customer_id → customer, notified_qty,
              notified_at, confirm_status)                 UK(recall_id, customer_id)
recall_return(id, recall_id → recall, notice_id → recall_notice, customer_id → customer,
              qty, location_id → location, received_at, disposed_qty, status)
recall_disposal(id, recall_id → recall, return_id → recall_return, method, qty,
                operator_id → sys_user, disposed_at)

receivable(id, receivable_no UK, customer_id → customer, source_type, source_id,
           amount, received_amount, status, created_at)    UK(source_type, source_id)
receipt(id, receipt_no UK, receivable_id → receivable, amount, method,
        received_at, operator_id → sys_user)

audit_log(id, user_id → sys_user, action, target_type, target_id, detail, ip, created_at)
price_change_log(id, drug_id → drug, field_name, old_value, new_value,
                 changed_by → sys_user, changed_at)
```

## 2. 范式说明

- **1NF**：所有列原子，无重复组；包装换算独立成 `drug_pack`，不写成 `"盒/10;箱/100"` 这样的复合字段。
- **2NF**：`purchase_order_item`、`sales_order_item` 等联合语义均以自增主键标识，非主属性依赖完整主键。
- **3NF**：供应商名称、药品名称不冗余传递在批次/流水上（`batch` 只存 `supplier_id`、`drug_id`）；历史语义所需的信息放在单据行快照列（`drug_name`、`drug_spec`、`unit_cost`），这些列依赖单据行而非主数据，属于刻意的反规范化以满足"历史记录保留当时含义"。
- 冗余可控：`inventory.qty_frozen` 可由流水推导，但为高频校验与锁粒度考虑保留为物化列，并以 CHECK 约束 + 流水对账保证一致。

## 3. 索引设计

| 表 | 索引 | 用途 |
| --- | --- | --- |
| drug | UK(code)、idx(generic_name) | 精确查、名称模糊前缀 |
| batch | UK(drug_id, batch_no)、idx(expiry_date, status)、idx(supplier_id) | 批次唯一定位、临期/过期扫描、供应商追溯 |
| inventory | UK(batch_id, location_id)、idx(location_id) | 行锁定位、库位盘点 |
| stock_ledger | UK(idem_key)、idx(batch_id, created_at)、idx(biz_type, biz_no) | 幂等、批次追溯、单据对账 |
| purchase_order | UK(order_no)、idx(supplier_id, status, created_at) | 供应商台账 |
| purchase_order_item | idx(po_id)、idx(drug_id) | 明细展开、按药品统计 |
| inbound_item | idx(inbound_id)、idx(po_item_id)、idx(batch_id) | 到货累计、批次来源 |
| sales_order | UK(order_no)、idx(customer_id, status, created_at) | 客户台账 |
| sales_order_item | idx(so_id)、idx(batch_id)、idx(drug_id, created_at 组合于订单) | 发货/退货累计 |
| delivery_item | idx(delivery_id)、idx(so_item_id) | 累计发货 |
| sales_return | idx(so_item_id)、idx(batch_id)、idx(customer_id, status) | 退货累计与待检列表 |
| recall_notice | UK(recall_id, customer_id) | 通知幂等 |
| receivable | UK(source_type, source_id)、idx(customer_id, status) | 应收唯一与账龄 |
| receipt | idx(receivable_id) | 收款明细 |

SQL 中所有外键均显式建索引，避免隐式锁表与全表扫描。

## 4. 关键计算口径

```sql
-- 4.1 可售批次候选（FEFO：先到期先出，临期置顶）
SELECT b.id, b.batch_no, b.expiry_date, DATEDIFF(b.expiry_date, CURDATE()) AS days_left,
       SUM(i.qty_available) AS available
FROM batch b JOIN inventory i ON i.batch_id = b.id
WHERE b.drug_id = ? AND b.status = 'NORMAL'
  AND b.expiry_date >= CURDATE()
GROUP BY b.id HAVING available > 0
ORDER BY b.expiry_date, b.id;

-- 4.2 收发存（按药品，区间）
SELECT d.id, d.generic_name,
       SUM(CASE WHEN l.biz_type IN ('PURCHASE_IN','SALE_RETURN_IN','RECALL_RETURN_IN','RETURN_RELEASE')
                THEN l.change_qty ELSE 0 END) AS in_qty,
       SUM(CASE WHEN l.biz_type IN ('SALE_OUT','RECALL_DISPOSE','RETURN_ISOLATE')
                THEN l.change_qty ELSE 0 END) AS out_qty,
       SUM(CASE WHEN l.biz_type = 'ADJUST' THEN l.change_qty ELSE 0 END) AS adjust_qty
FROM stock_ledger l JOIN batch b ON b.id = l.batch_id JOIN drug d ON d.id = b.drug_id
WHERE l.created_at >= ? AND l.created_at < ?
GROUP BY d.id;

-- 4.3 应收实收
SELECT customer_id, SUM(amount - received_amount) AS outstanding,
       SUM(received_amount) AS received
FROM receivable WHERE status <> 'CANCELLED' GROUP BY customer_id;
```

## 5. 与概念模型的对应

每个概念实体落为一个关系；1:N 联系通过外键实现，M:N 联系（如客户—召回通知、药品—包装单位）通过独立关系表或带唯一约束的明细表消解；`INVENTORY` 由"批次 × 库位"联系属性化而来，承载数量、冻结量与版本号。

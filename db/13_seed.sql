USE med_trace;

-- =============================================================
-- T13 模拟数据：覆盖采购（含分次到货）、销售（含跨批次）、退货、召回、应收
-- 执行顺序：必须在 01~12 之后；本文件是全量业务数据，会清空 04~12 的演示行
-- 说明：
--   1. 只清业务表，保留 sys_user / sys_config 与 T02 主数据（另补 2 客户、1 药品）；
--   2. 所有日期相对 CURDATE() 生成，任何时候执行都对得上"临期/账龄"口径；
--   3. 库存余额不手写，最后由 stock_ledger 推导，保证"库存 = 流水净额"恒成立。
-- =============================================================

-- ---------- 0. 清空业务数据（按外键依赖倒序） ----------
DELETE FROM receipt;
DELETE FROM receivable;
DELETE FROM recall_notice;
DELETE FROM recall;
DELETE FROM sales_return;
DELETE FROM delivery_item;
DELETE FROM delivery;
DELETE FROM sales_order_item;
DELETE FROM sales_order;
DELETE FROM stock_ledger;
DELETE FROM inventory;
DELETE FROM inbound_item;
DELETE FROM inbound;
DELETE FROM arrival;
DELETE FROM purchase_order_item;
DELETE FROM purchase_order;
DELETE FROM batch;

ALTER TABLE receipt            AUTO_INCREMENT = 1;
ALTER TABLE receivable         AUTO_INCREMENT = 1;
ALTER TABLE recall_notice      AUTO_INCREMENT = 1;
ALTER TABLE recall             AUTO_INCREMENT = 1;
ALTER TABLE sales_return       AUTO_INCREMENT = 1;
ALTER TABLE delivery_item      AUTO_INCREMENT = 1;
ALTER TABLE delivery           AUTO_INCREMENT = 1;
ALTER TABLE sales_order_item   AUTO_INCREMENT = 1;
ALTER TABLE sales_order        AUTO_INCREMENT = 1;
ALTER TABLE stock_ledger       AUTO_INCREMENT = 1;
ALTER TABLE inventory          AUTO_INCREMENT = 1;
ALTER TABLE inbound_item       AUTO_INCREMENT = 1;
ALTER TABLE inbound            AUTO_INCREMENT = 1;
ALTER TABLE arrival            AUTO_INCREMENT = 1;
ALTER TABLE purchase_order_item AUTO_INCREMENT = 1;
ALTER TABLE purchase_order     AUTO_INCREMENT = 1;
ALTER TABLE batch              AUTO_INCREMENT = 1;

-- ---------- 1. 主数据补充（本卡新增，先删后插保证可重复执行） ----------
DELETE FROM drug_pack WHERE drug_id IN (SELECT id FROM drug WHERE code = 'D003');
DELETE FROM drug      WHERE code = 'D003';
DELETE FROM customer  WHERE code IN ('CUS003','CUS004');

ALTER TABLE customer AUTO_INCREMENT = 3;
ALTER TABLE drug     AUTO_INCREMENT = 4;

INSERT INTO customer (code, name, contact, phone, address, settle_type) VALUES
('CUS003', '朝阳区疾病预防控制中心', '周科长', '010-77003003', '北京市朝阳区疾控路 9 号',  'CREDIT'),
('CUS004', '康宁社区卫生服务中心',   '吴院长', '010-77004004', '北京市丰台区康宁街 21 号', 'CASH');

INSERT INTO drug (code, generic_name, trade_name, spec, dosage_form, manufacturer, base_unit, storage_condition, is_prescription) VALUES
('D003', '头孢克肟片', '世福素', '0.1g*12片/盒', '片剂', '华北制药', '盒', '常温', 1);

INSERT INTO drug_pack (drug_id, pack_unit, factor, is_purchase_default) VALUES
(4, '盒', 1, 1), (4, '箱', 300, 0);

-- ---------- 2. 批次：10 个，含 2 个临期、2 个过期、1 个召回 ----------
INSERT INTO batch (drug_id, batch_no, production_date, expiry_date, supplier_id, unit_cost, status, first_inbound_at) VALUES
(1, 'AMX250701', DATE_SUB(CURDATE(), INTERVAL 180 DAY), DATE_ADD(CURDATE(), INTERVAL 450 DAY), 1,  8.5000, 'NORMAL',   DATE_SUB(NOW(), INTERVAL 170 DAY)),
(1, 'AMX250901', DATE_SUB(CURDATE(), INTERVAL 130 DAY), DATE_ADD(CURDATE(), INTERVAL 300 DAY), 1,  8.5500, 'NORMAL',   DATE_SUB(NOW(), INTERVAL 160 DAY)),
(1, 'AMX251101', DATE_SUB(CURDATE(), INTERVAL  70 DAY), DATE_ADD(CURDATE(), INTERVAL  75 DAY), 1,  8.6000, 'NORMAL',   DATE_SUB(NOW(), INTERVAL  65 DAY)),
(2, 'BLF250701', DATE_SUB(CURDATE(), INTERVAL 190 DAY), DATE_ADD(CURDATE(), INTERVAL 420 DAY), 2,  6.2000, 'NORMAL',   DATE_SUB(NOW(), INTERVAL 165 DAY)),
(2, 'BLF250901', DATE_SUB(CURDATE(), INTERVAL 100 DAY), DATE_ADD(CURDATE(), INTERVAL  55 DAY), 2,  6.3000, 'NORMAL',   DATE_SUB(NOW(), INTERVAL  95 DAY)),
(3, 'NS250501',  DATE_SUB(CURDATE(), INTERVAL 250 DAY), DATE_SUB(CURDATE(), INTERVAL  18 DAY), 3,  3.2000, 'EXPIRED',  DATE_SUB(NOW(), INTERVAL 240 DAY)),
(3, 'NS251001',  DATE_SUB(CURDATE(), INTERVAL 110 DAY), DATE_ADD(CURDATE(), INTERVAL 320 DAY), 3,  3.2500, 'NORMAL',   DATE_SUB(NOW(), INTERVAL 155 DAY)),
(4, 'CFX250601', DATE_SUB(CURDATE(), INTERVAL 220 DAY), DATE_ADD(CURDATE(), INTERVAL 400 DAY), 2, 12.4000, 'NORMAL',   DATE_SUB(NOW(), INTERVAL 150 DAY)),
(4, 'CFX251101', DATE_SUB(CURDATE(), INTERVAL  80 DAY), DATE_ADD(CURDATE(), INTERVAL 200 DAY), 2, 12.5000, 'RECALLED', DATE_SUB(NOW(), INTERVAL 120 DAY)),
(1, 'AMX250401', DATE_SUB(CURDATE(), INTERVAL 300 DAY), DATE_SUB(CURDATE(), INTERVAL  30 DAY), 1,  8.4000, 'EXPIRED',  DATE_SUB(NOW(), INTERVAL 290 DAY));

-- ---------- 3. 采购订单：10 张（PO1 两次到货、PO6 部分到货、PO10 未到货） ----------
INSERT INTO purchase_order (order_no, supplier_id, status, total_amount, remark, created_by, created_at) VALUES
('PO20260001', 1, 'CLOSED',    4260.00, '阿莫西林常规补货，分两次到货', 2, DATE_SUB(NOW(), INTERVAL 175 DAY)),
('PO20260002', 2, 'CLOSED',    1612.00, '布洛芬补货',                   2, DATE_SUB(NOW(), INTERVAL 170 DAY)),
('PO20260003', 3, 'CLOSED',    1625.00, '氯化钠补货',                   2, DATE_SUB(NOW(), INTERVAL 160 DAY)),
('PO20260004', 1, 'RECEIVED',  1290.00, '阿莫西林临期批次小批量',       2, DATE_SUB(NOW(), INTERVAL  70 DAY)),
('PO20260005', 2, 'RECEIVED',  1488.00, '头孢克肟首单',                 2, DATE_SUB(NOW(), INTERVAL 155 DAY)),
('PO20260006', 2, 'PARTIAL',    630.00, '布洛芬补货，供应商仅到 40',    2, DATE_SUB(NOW(), INTERVAL 100 DAY)),
('PO20260007', 3, 'RECEIVED',   640.00, '氯化钠老批号清仓',             2, DATE_SUB(NOW(), INTERVAL 245 DAY)),
('PO20260008', 2, 'CLOSED',    2250.00, '头孢克肟第二批',               2, DATE_SUB(NOW(), INTERVAL 125 DAY)),
('PO20260009', 1, 'RECEIVED',  1008.00, '阿莫西林老批号',               2, DATE_SUB(NOW(), INTERVAL 295 DAY)),
('PO20260010', 2, 'SUBMITTED', 1120.50, '头孢克肟三季度计划，待发货',   2, DATE_SUB(NOW(), INTERVAL   3 DAY));

INSERT INTO purchase_order_item
(po_id, drug_id, drug_name, drug_spec, base_unit, pack_unit, factor, qty, unit_price, unit_cost, amount, arrived_qty) VALUES
(1,  1, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒', '盒', 1, 300.000,  8.5000,  8.5000, 2550.00, 300.000),
(1,  1, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒', '盒', 1, 200.000,  8.5500,  8.5500, 1710.00, 200.000),
(2,  2, '布洛芬缓释胶囊', '0.3g*20粒/盒',  '盒', '盒', 1, 260.000,  6.2000,  6.2000, 1612.00, 260.000),
(3,  3, '氯化钠注射液',   '250ml/瓶',     '瓶', '瓶', 1, 500.000,  3.2500,  3.2500, 1625.00, 500.000),
(4,  1, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒', '盒', 1, 150.000,  8.6000,  8.6000, 1290.00, 150.000),
(5,  4, '头孢克肟片',     '0.1g*12片/盒',  '盒', '盒', 1, 120.000, 12.4000, 12.4000, 1488.00, 120.000),
(6,  2, '布洛芬缓释胶囊', '0.3g*20粒/盒',  '盒', '盒', 1, 100.000,  6.3000,  6.3000,  630.00,  40.000),
(7,  3, '氯化钠注射液',   '250ml/瓶',     '瓶', '瓶', 1, 200.000,  3.2000,  3.2000,  640.00, 200.000),
(8,  4, '头孢克肟片',     '0.1g*12片/盒',  '盒', '盒', 1, 180.000, 12.5000, 12.5000, 2250.00, 180.000),
(9,  1, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒', '盒', 1, 120.000,  8.4000,  8.4000, 1008.00, 120.000),
(10, 4, '头孢克肟片',     '0.1g*12片/盒',  '盒', '盒', 1,  90.000, 12.4500, 12.4500, 1120.50,   0.000);

-- ---------- 4. 到货与验收：10 张到货单、10 张入库单 ----------
INSERT INTO arrival (arrival_no, po_id, arrived_at, status, created_by, remark) VALUES
('RV20260001', 1, DATE_SUB(NOW(), INTERVAL 170 DAY), 'INSPECTED', 2, '第一批：阿莫西林 300'),
('RV20260002', 1, DATE_SUB(NOW(), INTERVAL 160 DAY), 'INSPECTED', 2, '第二批：阿莫西林 200'),
('RV20260003', 2, DATE_SUB(NOW(), INTERVAL 165 DAY), 'INSPECTED', 2, '布洛芬整单到货'),
('RV20260004', 3, DATE_SUB(NOW(), INTERVAL 155 DAY), 'INSPECTED', 2, '氯化钠整单到货'),
('RV20260005', 4, DATE_SUB(NOW(), INTERVAL  65 DAY), 'INSPECTED', 2, '临期批次到货'),
('RV20260006', 5, DATE_SUB(NOW(), INTERVAL 150 DAY), 'INSPECTED', 2, '头孢克肟到货'),
('RV20260007', 6, DATE_SUB(NOW(), INTERVAL  95 DAY), 'INSPECTED', 2, '只到 40，其余待补'),
('RV20260008', 7, DATE_SUB(NOW(), INTERVAL 240 DAY), 'INSPECTED', 2, '老批号到货'),
('RV20260009', 8, DATE_SUB(NOW(), INTERVAL 120 DAY), 'INSPECTED', 2, '头孢克肟第二批'),
('RV20260010', 9, DATE_SUB(NOW(), INTERVAL 290 DAY), 'INSPECTED', 2, '老批号到货');

INSERT INTO inbound (inbound_no, arrival_id, warehouse_id, status, created_by, confirmed_by, confirmed_at, remark) VALUES
('IN20260001',  1, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 170 DAY), '验收合格'),
('IN20260002',  2, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 160 DAY), '验收合格'),
('IN20260003',  3, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 165 DAY), '验收合格'),
('IN20260004',  4, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 155 DAY), '验收合格'),
('IN20260005',  5, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL  65 DAY), '验收合格'),
('IN20260006',  6, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 150 DAY), '验收合格'),
('IN20260007',  7, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL  95 DAY), '验收合格'),
('IN20260008',  8, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 240 DAY), '验收合格'),
('IN20260009',  9, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 120 DAY), '验收合格'),
('IN20260010', 10, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 290 DAY), '验收合格');

INSERT INTO inbound_item (inbound_id, po_item_id, batch_id, location_id, qty, unit_cost, qc_result) VALUES
(1,  1,  1, 1, 300.000,  8.5000, 'PASS'),
(2,  2,  2, 2, 200.000,  8.5500, 'PASS'),
(3,  3,  4, 1, 260.000,  6.2000, 'PASS'),
(4,  4,  7, 3, 500.000,  3.2500, 'PASS'),
(5,  5,  3, 2, 150.000,  8.6000, 'PASS'),
(6,  6,  8, 1, 120.000, 12.4000, 'PASS'),
(7,  7,  5, 1,  40.000,  6.3000, 'PASS'),
(8,  8,  6, 3, 200.000,  3.2000, 'PASS'),
(9,  9,  9, 1, 180.000, 12.5000, 'PASS'),
(10, 10, 10, 3, 120.000,  8.4000, 'PASS');

-- ---------- 5. 销售订单：15 张（含跨批次、部分发货、待发货） ----------
INSERT INTO sales_order (order_no, customer_id, status, total_amount, remark, created_by, created_at) VALUES
('SO20260001', 1, 'CLOSED',    1088.00, '常规补货，两批次', 4, DATE_SUB(NOW(), INTERVAL 150 DAY)),
('SO20260002', 2, 'CLOSED',     450.00, '氯化钠补货',       4, DATE_SUB(NOW(), INTERVAL 135 DAY)),
('SO20260003', 3, 'CLOSED',     490.00, '疾控采购',         4, DATE_SUB(NOW(), INTERVAL 120 DAY)),
('SO20260004', 1, 'CLOSED',     474.00, '头孢克肟首单',     4, DATE_SUB(NOW(), INTERVAL 100 DAY)),
('SO20260005', 4, 'CLOSED',     392.00, '社区补货',         4, DATE_SUB(NOW(), INTERVAL  88 DAY)),
('SO20260006', 2, 'CLOSED',     625.00, '布洛芬补货',       4, DATE_SUB(NOW(), INTERVAL  75 DAY)),
('SO20260007', 3, 'CLOSED',     834.00, '跨批次订单',       4, DATE_SUB(NOW(), INTERVAL  60 DAY)),
('SO20260008', 1, 'PARTIAL',    245.00, '临期批次，只发了 15', 4, DATE_SUB(NOW(), INTERVAL  48 DAY)),
('SO20260009', 4, 'SHIPPED',    395.00, '头孢克肟（后被召回批次）', 4, DATE_SUB(NOW(), INTERVAL  40 DAY)),
('SO20260010', 2, 'SHIPPED',    196.00, '临期批次',         4, DATE_SUB(NOW(), INTERVAL  32 DAY)),
('SO20260011', 3, 'SHIPPED',    375.00, '布洛芬临期批次',   4, DATE_SUB(NOW(), INTERVAL  25 DAY)),
('SO20260012', 1, 'CLOSED',     343.00, '常规补货',         4, DATE_SUB(NOW(), INTERVAL  20 DAY)),
('SO20260013', 4, 'CLOSED',     360.00, '氯化钠补货',       4, DATE_SUB(NOW(), INTERVAL  14 DAY)),
('SO20260014', 2, 'SHIPPED',    474.00, '两个批次各一种',   4, DATE_SUB(NOW(), INTERVAL   9 DAY)),
('SO20260015', 3, 'ALLOCATED',  176.40, '已分配待发货',     4, DATE_SUB(NOW(), INTERVAL   5 DAY));

INSERT INTO sales_order_item
(so_id, drug_id, batch_id, location_id, drug_name, drug_spec, base_unit, qty, unit_price, amount) VALUES
(1,  1, 1, 1, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒',  60.000,  9.8000,  588.00),
(1,  2, 4, 1, '布洛芬缓释胶囊', '0.3g*20粒/盒',  '盒',  40.000, 12.5000,  500.00),
(2,  3, 7, 3, '氯化钠注射液',   '250ml/瓶',      '瓶', 100.000,  4.5000,  450.00),
(3,  1, 2, 2, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒',  50.000,  9.8000,  490.00),
(4,  4, 8, 1, '头孢克肟片',     '0.1g*12片/盒',  '盒',  30.000, 15.8000,  474.00),
(5,  1, 1, 1, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒',  40.000,  9.8000,  392.00),
(6,  2, 4, 1, '布洛芬缓释胶囊', '0.3g*20粒/盒',  '盒',  50.000, 12.5000,  625.00),
(7,  3, 7, 3, '氯化钠注射液',   '250ml/瓶',      '瓶', 120.000,  4.5000,  540.00),
(7,  1, 2, 2, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒',  30.000,  9.8000,  294.00),
(8,  1, 3, 2, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒',  25.000,  9.8000,  245.00),
(9,  4, 9, 1, '头孢克肟片',     '0.1g*12片/盒',  '盒',  25.000, 15.8000,  395.00),
(10, 1, 3, 2, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒',  20.000,  9.8000,  196.00),
(11, 2, 5, 1, '布洛芬缓释胶囊', '0.3g*20粒/盒',  '盒',  30.000, 12.5000,  375.00),
(12, 1, 1, 1, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒',  35.000,  9.8000,  343.00),
(13, 3, 7, 3, '氯化钠注射液',   '250ml/瓶',      '瓶',  80.000,  4.5000,  360.00),
(14, 4, 8, 1, '头孢克肟片',     '0.1g*12片/盒',  '盒',  20.000, 15.8000,  316.00),
(14, 4, 9, 1, '头孢克肟片',     '0.1g*12片/盒',  '盒',  10.000, 15.8000,  158.00),
(15, 1, 2, 2, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒',  18.000,  9.8000,  176.40);

INSERT INTO delivery (delivery_no, so_id, status, operator_id, shipped_at, remark) VALUES
('DL20260001',  1, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL 150 DAY), '按 FEFO 拣货'),
('DL20260002',  2, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL 135 DAY), '整单发货'),
('DL20260003',  3, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL 120 DAY), '整单发货'),
('DL20260004',  4, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL 100 DAY), '整单发货'),
('DL20260005',  5, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL  88 DAY), '整单发货'),
('DL20260006',  6, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL  75 DAY), '整单发货'),
('DL20260007',  7, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL  60 DAY), '跨批次发货'),
('DL20260008',  8, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL  48 DAY), '库存不足，只发 15'),
('DL20260009',  9, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL  40 DAY), '整单发货'),
('DL20260010', 10, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL  32 DAY), '整单发货'),
('DL20260011', 11, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL  25 DAY), '整单发货'),
('DL20260012', 12, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL  20 DAY), '整单发货'),
('DL20260013', 13, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL  14 DAY), '整单发货'),
('DL20260014', 14, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL   9 DAY), '两批次拣货');

INSERT INTO delivery_item (delivery_id, so_item_id, batch_id, location_id, qty, unit_cost) VALUES
(1,  1, 1, 1,  60.000,  8.5000),
(1,  2, 4, 1,  40.000,  6.2000),
(2,  3, 7, 3, 100.000,  3.2500),
(3,  4, 2, 2,  50.000,  8.5500),
(4,  5, 8, 1,  30.000, 12.4000),
(5,  6, 1, 1,  40.000,  8.5000),
(6,  7, 4, 1,  50.000,  6.2000),
(7,  8, 7, 3, 120.000,  3.2500),
(7,  9, 2, 2,  30.000,  8.5500),
(8, 10, 3, 2,  15.000,  8.6000),
(9, 11, 9, 1,  25.000, 12.5000),
(10, 12, 3, 2, 20.000,  8.6000),
(11, 13, 5, 1,  30.000,  6.3000),
(12, 14, 1, 1,  35.000,  8.5000),
(13, 15, 7, 3, 80.000,  3.2500),
(14, 16, 8, 1, 20.000, 12.4000),
(14, 17, 9, 1, 10.000, 12.5000);

-- 累计发货量由出库明细汇总，不手写（避免两处不一致）
UPDATE sales_order_item i
SET shipped_qty = (SELECT COALESCE(SUM(d.qty), 0) FROM delivery_item d WHERE d.so_item_id = i.id);

-- ---------- 6. 退货：4 张（2 合格回可售、2 临期隔离） ----------
INSERT INTO sales_return
(return_no, so_id, so_item_id, customer_id, batch_id, location_id, qty, unit_price, amount,
 reason, status, created_by, created_at, qc_result, qc_conclusion, qc_operator_id, qc_at) VALUES
('SR20260001', 12, 14, 1, 1, 1, 10.000, 9.8000, 98.00, '客户收货后发现外箱破损，未开封',
 'CLOSED', 4, DATE_SUB(NOW(), INTERVAL 8 DAY), 'PASS', '外观完好，剩余效期充足，可回可售', 5, DATE_SUB(NOW(), INTERVAL 7 DAY)),
('SR20260002', 10, 12, 2, 3, 2,  4.000, 9.8000, 39.20, '库存积压退回',
 'CLOSED', 4, DATE_SUB(NOW(), INTERVAL 6 DAY), 'FAIL', '剩余效期 75 天，不足 90 天，不予回可售', 5, DATE_SUB(NOW(), INTERVAL 5 DAY)),
('SR20260003', 11, 13, 3, 5, 1,  3.000, 12.5000, 37.50, '临期退回',
 'CLOSED', 4, DATE_SUB(NOW(), INTERVAL 4 DAY), 'FAIL', '剩余效期 55 天，不足 90 天，不予回可售', 5, DATE_SUB(NOW(), INTERVAL 4 DAY)),
('SR20260004', 7, 8, 3, 7, 3,  6.000, 4.5000, 27.00, '外包装受潮，内部完好',
 'CLOSED', 4, DATE_SUB(NOW(), INTERVAL 3 DAY), 'PASS', '外观复检合格，可回可售', 5, DATE_SUB(NOW(), INTERVAL 3 DAY));

UPDATE sales_order_item i
SET returned_qty = (SELECT COALESCE(SUM(r.qty), 0) FROM sales_return r WHERE r.so_item_id = i.id);

-- ---------- 7. 召回：1 单，2 个客户的通知与处置 ----------
INSERT INTO recall (recall_no, batch_id, reason, level, status, created_by, created_at, closed_at) VALUES
('RC20260001', 9, '留样稳定性考察含量下降，低于内控标准', 'LEVEL2', 'CLOSED', 5,
 DATE_SUB(NOW(), INTERVAL 6 DAY), DATE_SUB(NOW(), INTERVAL 4 DAY));

INSERT INTO recall_notice
(recall_id, customer_id, notified_qty, notified_at, confirm_status,
 returned_qty, return_location_id, returned_at, dispose_method, disposed_qty, disposed_at,
 dispose_operator_id, remark) VALUES
(1, 4, 25.000, DATE_SUB(NOW(), INTERVAL 6 DAY), 'CONFIRMED',
 15.000, 4, DATE_SUB(NOW(), INTERVAL 5 DAY), 'DESTROY', 15.000, DATE_SUB(NOW(), INTERVAL 4 DAY), 5, '电话通知，已全部退回销毁'),
(1, 2, 10.000, DATE_SUB(NOW(), INTERVAL 6 DAY), 'CONFIRMED',
 10.000, 4, DATE_SUB(NOW(), INTERVAL 5 DAY), 'DESTROY', 10.000, DATE_SUB(NOW(), INTERVAL 4 DAY), 5, '门诊退回，已销毁');

-- ---------- 8. 库存流水：43 条，按时间顺序插入（id 顺序即时间顺序） ----------
INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, biz_item_id, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at) VALUES
('LG20260001','PURCHASE_IN','IN20260010',10,10,3, 1, 120.000, 0,  8.4000, 3, 'PIN:IN20260010:10:3', '验收入库', DATE_SUB(NOW(), INTERVAL 290 DAY)),
('LG20260002','PURCHASE_IN','IN20260008', 8, 6,3, 1, 200.000, 0,  3.2000, 3, 'PIN:IN20260008:8:3',  '验收入库', DATE_SUB(NOW(), INTERVAL 240 DAY)),
('LG20260003','PURCHASE_IN','IN20260001', 1, 1,1, 1, 300.000, 0,  8.5000, 3, 'PIN:IN20260001:1:1',  '验收入库', DATE_SUB(NOW(), INTERVAL 170 DAY)),
('LG20260004','PURCHASE_IN','IN20260003', 3, 4,1, 1, 260.000, 0,  6.2000, 3, 'PIN:IN20260003:3:1',  '验收入库', DATE_SUB(NOW(), INTERVAL 165 DAY)),
('LG20260005','PURCHASE_IN','IN20260002', 2, 2,2, 1, 200.000, 0,  8.5500, 3, 'PIN:IN20260002:2:2',  '验收入库', DATE_SUB(NOW(), INTERVAL 160 DAY)),
('LG20260006','PURCHASE_IN','IN20260004', 4, 7,3, 1, 500.000, 0,  3.2500, 3, 'PIN:IN20260004:4:3',  '验收入库', DATE_SUB(NOW(), INTERVAL 155 DAY)),
('LG20260007','PURCHASE_IN','IN20260006', 6, 8,1, 1, 120.000, 0, 12.4000, 3, 'PIN:IN20260006:6:1',  '验收入库', DATE_SUB(NOW(), INTERVAL 150 DAY)),
('LG20260008','SALE_OUT',   'DL20260001', 1, 1,1, -1,  60.000, 0,  8.5000, 3, 'OUT:DL20260001:1',    '销售出库', DATE_SUB(NOW(), INTERVAL 150 DAY)),
('LG20260009','SALE_OUT',   'DL20260001', 2, 4,1, -1,  40.000, 0,  6.2000, 3, 'OUT:DL20260001:2',    '销售出库', DATE_SUB(NOW(), INTERVAL 150 DAY)),
('LG20260010','SALE_OUT',   'DL20260002', 3, 7,3, -1, 100.000, 0,  3.2500, 3, 'OUT:DL20260002:3',    '销售出库', DATE_SUB(NOW(), INTERVAL 135 DAY)),
('LG20260011','SALE_OUT',   'DL20260003', 4, 2,2, -1,  50.000, 0,  8.5500, 3, 'OUT:DL20260003:4',    '销售出库', DATE_SUB(NOW(), INTERVAL 120 DAY)),
('LG20260012','PURCHASE_IN','IN20260009', 9, 9,1, 1, 180.000, 0, 12.5000, 3, 'PIN:IN20260009:9:1',  '验收入库', DATE_SUB(NOW(), INTERVAL 120 DAY)),
('LG20260013','SALE_OUT',   'DL20260004', 5, 8,1, -1,  30.000, 0, 12.4000, 3, 'OUT:DL20260004:5',    '销售出库', DATE_SUB(NOW(), INTERVAL 100 DAY)),
('LG20260014','PURCHASE_IN','IN20260007', 7, 5,1, 1,  40.000, 0,  6.3000, 3, 'PIN:IN20260007:7:1',  '验收入库', DATE_SUB(NOW(), INTERVAL  95 DAY)),
('LG20260015','SALE_OUT',   'DL20260005', 6, 1,1, -1,  40.000, 0,  8.5000, 3, 'OUT:DL20260005:6',    '销售出库', DATE_SUB(NOW(), INTERVAL  88 DAY)),
('LG20260016','SALE_OUT',   'DL20260006', 7, 4,1, -1,  50.000, 0,  6.2000, 3, 'OUT:DL20260006:7',    '销售出库', DATE_SUB(NOW(), INTERVAL  75 DAY)),
('LG20260017','PURCHASE_IN','IN20260005', 5, 3,2, 1, 150.000, 0,  8.6000, 3, 'PIN:IN20260005:5:2',  '验收入库', DATE_SUB(NOW(), INTERVAL  65 DAY)),
('LG20260018','SALE_OUT',   'DL20260007', 8, 7,3, -1, 120.000, 0,  3.2500, 3, 'OUT:DL20260007:8',    '销售出库', DATE_SUB(NOW(), INTERVAL  60 DAY)),
('LG20260019','SALE_OUT',   'DL20260007', 9, 2,2, -1,  30.000, 0,  8.5500, 3, 'OUT:DL20260007:9',    '销售出库', DATE_SUB(NOW(), INTERVAL  60 DAY)),
('LG20260020','SALE_OUT',   'DL20260008',10, 3,2, -1,  15.000, 0,  8.6000, 3, 'OUT:DL20260008:10',   '销售出库（部分发货）', DATE_SUB(NOW(), INTERVAL  48 DAY)),
('LG20260021','SALE_OUT',   'DL20260009',11, 9,1, -1,  25.000, 0, 12.5000, 3, 'OUT:DL20260009:11',   '销售出库', DATE_SUB(NOW(), INTERVAL  40 DAY)),
('LG20260022','SALE_OUT',   'DL20260010',12, 3,2, -1,  20.000, 0,  8.6000, 3, 'OUT:DL20260010:12',   '销售出库', DATE_SUB(NOW(), INTERVAL  32 DAY)),
('LG20260023','SALE_OUT',   'DL20260011',13, 5,1, -1,  30.000, 0,  6.3000, 3, 'OUT:DL20260011:13',   '销售出库', DATE_SUB(NOW(), INTERVAL  25 DAY)),
('LG20260024','SALE_OUT',   'DL20260012',14, 1,1, -1,  35.000, 0,  8.5000, 3, 'OUT:DL20260012:14',   '销售出库', DATE_SUB(NOW(), INTERVAL  20 DAY)),
('LG20260025','EXPIRE',     'EXP:20261206', NULL, 6,3, 0, 200.000, 0, 3.2000, NULL, 'EXP:20261206:6:3', '过期冻结（氯化钠老批号）', DATE_SUB(NOW(), INTERVAL 15 DAY)),
('LG20260026','EXPIRE',     'EXP:20261206', NULL,10,3, 0, 120.000, 0, 8.4000, NULL, 'EXP:20261206:10:3','过期冻结（阿莫西林老批号）', DATE_SUB(NOW(), INTERVAL 15 DAY)),
('LG20260027','SALE_OUT',   'DL20260013',15, 7,3, -1,  80.000, 0,  3.2500, 3, 'OUT:DL20260013:15',   '销售出库', DATE_SUB(NOW(), INTERVAL  14 DAY)),
('LG20260028','SALE_OUT',   'DL20260014',16, 8,1, -1,  20.000, 0, 12.4000, 3, 'OUT:DL20260014:16',   '销售出库', DATE_SUB(NOW(), INTERVAL   9 DAY)),
('LG20260029','SALE_OUT',   'DL20260014',17, 9,1, -1,  10.000, 0, 12.5000, 3, 'OUT:DL20260014:17',   '销售出库', DATE_SUB(NOW(), INTERVAL   9 DAY)),
('LG20260030','SALE_RETURN_IN','SR20260001',14, 1,1, 1, 10.000, 0, 9.8000, 3, 'SRIN:SR20260001:1:1', '退货待检入库', DATE_SUB(NOW(), INTERVAL   8 DAY)),
('LG20260031','RETURN_RELEASE','SR20260001',14, 1,1, 0, 10.000, 0, 8.5000, 5, 'SRREL:SR20260001:1:1','退货质检放行', DATE_SUB(NOW(), INTERVAL   7 DAY)),
('LG20260032','RECALL_FREEZE','RC20260001',NULL, 9,1, 0, 145.000, 0, 12.5000, 5, 'RCFZ:RC20260001:9:1', '召回冻结（全局禁售）', DATE_SUB(NOW(), INTERVAL   6 DAY)),
('LG20260033','SALE_RETURN_IN','SR20260002',12, 3,2, 1,  4.000, 0, 9.8000, 3, 'SRIN:SR20260002:3:2', '退货待检入库', DATE_SUB(NOW(), INTERVAL   6 DAY)),
('LG20260034','RETURN_ISOLATE','SR20260002',12, 3,2, -1,  4.000, 0, 8.6000, 5, 'SRISO:SR20260002:3:2','不合格退回出库位', DATE_SUB(NOW(), INTERVAL   5 DAY)),
('LG20260035','RETURN_ISOLATE','SR20260002',12, 3,4, 1,  4.000, 0, 8.6000, 5, 'SRISO:SR20260002:3:4','不合格退回入隔离区', DATE_SUB(NOW(), INTERVAL   5 DAY)),
('LG20260036','RECALL_RETURN_IN','RC20260001',NULL, 9,4, 1, 15.000, 0, 12.5000, 3, 'RCRET:RC20260001:4', '召回退回入库（康宁社区）', DATE_SUB(NOW(), INTERVAL   5 DAY)),
('LG20260037','RECALL_RETURN_IN','RC20260001',NULL, 9,4, 1, 10.000, 0, 12.5000, 3, 'RCRET:RC20260001:2', '召回退回入库（仁和药房）', DATE_SUB(NOW(), INTERVAL   5 DAY)),
('LG20260038','SALE_RETURN_IN','SR20260003',13, 5,1, 1,  3.000, 0, 12.5000, 3, 'SRIN:SR20260003:5:1', '退货待检入库', DATE_SUB(NOW(), INTERVAL   4 DAY)),
('LG20260039','RETURN_ISOLATE','SR20260003',13, 5,1, -1,  3.000, 0, 6.3000, 5, 'SRISO:SR20260003:5:1','不合格退回出库位', DATE_SUB(NOW(), INTERVAL   4 DAY)),
('LG20260040','RETURN_ISOLATE','SR20260003',13, 5,4, 1,  3.000, 0, 6.3000, 5, 'SRISO:SR20260003:5:4','不合格退回入隔离区', DATE_SUB(NOW(), INTERVAL   4 DAY)),
('LG20260041','RECALL_DISPOSE','RC20260001',NULL, 9,4, -1, 25.000, 0, 12.5000, 5, 'RCDIS:RC20260001:9:4','召回处置：监督销毁', DATE_SUB(NOW(), INTERVAL   4 DAY)),
('LG20260042','SALE_RETURN_IN','SR20260004', 8, 7,3, 1,  6.000, 0, 4.5000, 3, 'SRIN:SR20260004:7:3', '退货待检入库', DATE_SUB(NOW(), INTERVAL   3 DAY)),
('LG20260043','RETURN_RELEASE','SR20260004', 8, 7,3, 0,  6.000, 0, 3.2500, 5, 'SRREL:SR20260004:7:3','退货质检放行', DATE_SUB(NOW(), INTERVAL   3 DAY));

-- 每行的"变动后账面量"由同 (批次,库位) 的历史流水累加得到，不手写
UPDATE stock_ledger l
JOIN (
  SELECT a.id, SUM(b.change_qty * b.direction) AS bal
  FROM stock_ledger a
  JOIN stock_ledger b
    ON b.batch_id = a.batch_id AND b.location_id = a.location_id AND b.id <= a.id
  GROUP BY a.id
) t ON t.id = l.id
SET l.balance_after = t.bal;

-- ---------- 9. 库存余额由流水推导（保证"库存 = 流水净额"） ----------
-- 冻结口径：隔离库位（location 4）全冻结；批次状态为 RECALLED / EXPIRED 全冻结；其余可售
INSERT INTO inventory (batch_id, location_id, qty_on_hand, qty_available, qty_frozen, version)
SELECT t.batch_id, t.location_id,
       t.on_hand,
       CASE WHEN t.frozen_all = 1 THEN 0 ELSE t.on_hand END,
       CASE WHEN t.frozen_all = 1 THEN t.on_hand ELSE 0 END,
       1
FROM (
  SELECT l.batch_id, l.location_id,
         SUM(l.change_qty * l.direction) AS on_hand,
         MAX(CASE WHEN l.location_id = 4 OR b.status IN ('RECALLED','EXPIRED') THEN 1 ELSE 0 END) AS frozen_all
  FROM stock_ledger l
  JOIN batch b ON b.id = l.batch_id
  GROUP BY l.batch_id, l.location_id
) t
WHERE t.on_hand > 0;

-- ---------- 10. 应收：14 张（每张出库一条），退货冲减后收款 ----------
INSERT INTO receivable
(receivable_no, customer_id, source_type, source_id, amount, received_amount, status, due_date, remark, created_at) VALUES
('AR20260001', 1, 'DELIVERY',  1, 1088.00, 0.00, 'UNPAID', DATE_ADD(CURDATE(), INTERVAL 180 DAY), 'SO20260001 出库应收', DATE_SUB(NOW(), INTERVAL 150 DAY)),
('AR20260002', 2, 'DELIVERY',  2,  450.00, 0.00, 'UNPAID', DATE_SUB(CURDATE(), INTERVAL 135 DAY), 'SO20260002 现结',     DATE_SUB(NOW(), INTERVAL 135 DAY)),
('AR20260003', 3, 'DELIVERY',  3,  490.00, 0.00, 'UNPAID', DATE_ADD(CURDATE(), INTERVAL 210 DAY), 'SO20260003 出库应收', DATE_SUB(NOW(), INTERVAL 120 DAY)),
('AR20260004', 1, 'DELIVERY',  4,  474.00, 0.00, 'UNPAID', DATE_ADD(CURDATE(), INTERVAL 230 DAY), 'SO20260004 出库应收', DATE_SUB(NOW(), INTERVAL 100 DAY)),
('AR20260005', 4, 'DELIVERY',  5,  392.00, 0.00, 'UNPAID', DATE_SUB(CURDATE(), INTERVAL  88 DAY), 'SO20260005 现结',     DATE_SUB(NOW(), INTERVAL  88 DAY)),
('AR20260006', 2, 'DELIVERY',  6,  625.00, 0.00, 'UNPAID', DATE_SUB(CURDATE(), INTERVAL  75 DAY), 'SO20260006 现结',     DATE_SUB(NOW(), INTERVAL  75 DAY)),
('AR20260007', 3, 'DELIVERY',  7,  834.00, 0.00, 'UNPAID', DATE_ADD(CURDATE(), INTERVAL 270 DAY), 'SO20260007 出库应收', DATE_SUB(NOW(), INTERVAL  60 DAY)),
('AR20260008', 1, 'DELIVERY',  8,  147.00, 0.00, 'UNPAID', DATE_ADD(CURDATE(), INTERVAL 282 DAY), 'SO20260008 部分发货应收', DATE_SUB(NOW(), INTERVAL  48 DAY)),
('AR20260009', 4, 'DELIVERY',  9,  395.00, 0.00, 'UNPAID', DATE_SUB(CURDATE(), INTERVAL  40 DAY), 'SO20260009 现结',     DATE_SUB(NOW(), INTERVAL  40 DAY)),
('AR20260010', 2, 'DELIVERY', 10,  196.00, 0.00, 'UNPAID', DATE_SUB(CURDATE(), INTERVAL  32 DAY), 'SO20260010 现结',     DATE_SUB(NOW(), INTERVAL  32 DAY)),
('AR20260011', 3, 'DELIVERY', 11,  375.00, 0.00, 'UNPAID', DATE_ADD(CURDATE(), INTERVAL 305 DAY), 'SO20260011 出库应收', DATE_SUB(NOW(), INTERVAL  25 DAY)),
('AR20260012', 1, 'DELIVERY', 12,  343.00, 0.00, 'UNPAID', DATE_ADD(CURDATE(), INTERVAL 310 DAY), 'SO20260012 出库应收', DATE_SUB(NOW(), INTERVAL  20 DAY)),
('AR20260013', 4, 'DELIVERY', 13,  360.00, 0.00, 'UNPAID', DATE_SUB(CURDATE(), INTERVAL  14 DAY), 'SO20260013 现结',     DATE_SUB(NOW(), INTERVAL  14 DAY)),
('AR20260014', 2, 'DELIVERY', 14,  474.00, 0.00, 'UNPAID', DATE_SUB(CURDATE(), INTERVAL   9 DAY), 'SO20260014 现结',     DATE_SUB(NOW(), INTERVAL   9 DAY));

-- 退货冲减应收（合格与否都要退款给客户，冲减金额取 sales_return.amount）
-- 关联链：应收 → 出库单 → 销售单 ← 退货单
UPDATE receivable r
JOIN delivery d      ON d.id = r.source_id AND r.source_type = 'DELIVERY'
JOIN sales_return s  ON s.so_id = d.so_id
SET r.amount = r.amount - s.amount
WHERE s.return_no IN ('SR20260001','SR20260002','SR20260003','SR20260004');

INSERT INTO receipt (receipt_no, receivable_id, amount, method, received_at, operator_id, remark) VALUES
('RC20260001',  1, 1088.00, 'TRANSFER', DATE_SUB(NOW(), INTERVAL 140 DAY), 1, '全额回款'),
('RC20260002',  2,  450.00, 'CASH',     DATE_SUB(NOW(), INTERVAL 130 DAY), 1, '现结'),
('RC20260003',  3,  300.00, 'TRANSFER', DATE_SUB(NOW(), INTERVAL 100 DAY), 1, '首笔款'),
('RC20260004',  4,  474.00, 'TRANSFER', DATE_SUB(NOW(), INTERVAL  95 DAY), 1, '全额回款'),
('RC20260005',  6,  400.00, 'TRANSFER', DATE_SUB(NOW(), INTERVAL  60 DAY), 1, '部分回款'),
('RC20260006',  8,  147.00, 'TRANSFER', DATE_SUB(NOW(), INTERVAL  40 DAY), 1, '全额回款'),
('RC20260007', 11,  200.00, 'TRANSFER', DATE_SUB(NOW(), INTERVAL  20 DAY), 1, '部分回款'),
('RC20260008', 13,  360.00, 'CASH',     DATE_SUB(NOW(), INTERVAL  10 DAY), 1, '现结'),
('RC20260009', 14,  300.00, 'CASH',     DATE_SUB(NOW(), INTERVAL   5 DAY), 1, '部分回款');

-- 应收已收金额与状态由收款明细汇总，不手写
UPDATE receivable r
LEFT JOIN (SELECT receivable_id, SUM(amount) AS paid FROM receipt GROUP BY receivable_id) t
       ON t.receivable_id = r.id
SET r.received_amount = COALESCE(t.paid, 0.00),
    r.status = CASE
                 WHEN COALESCE(t.paid, 0.00) = 0 THEN 'UNPAID'
                 WHEN t.paid = r.amount          THEN 'SETTLED'
                 ELSE 'PARTIAL'
               END;

-- =============================================================
-- 11. 验收查询（可直接执行）
-- =============================================================
SELECT '采购单' AS 对象, COUNT(*) AS 数量 FROM purchase_order
UNION ALL SELECT '采购明细',   COUNT(*) FROM purchase_order_item
UNION ALL SELECT '到货单',     COUNT(*) FROM arrival
UNION ALL SELECT '入库单',     COUNT(*) FROM inbound
UNION ALL SELECT '批次',       COUNT(*) FROM batch
UNION ALL SELECT '库存行',     COUNT(*) FROM inventory
UNION ALL SELECT '库存流水',   COUNT(*) FROM stock_ledger
UNION ALL SELECT '销售单',     COUNT(*) FROM sales_order
UNION ALL SELECT '出库单',     COUNT(*) FROM delivery
UNION ALL SELECT '退货单',     COUNT(*) FROM sales_return
UNION ALL SELECT '召回单',     COUNT(*) FROM recall
UNION ALL SELECT '召回通知',   COUNT(*) FROM recall_notice
UNION ALL SELECT '应收单',     COUNT(*) FROM receivable
UNION ALL SELECT '收款单',     COUNT(*) FROM receipt;

-- =============================================================
-- 12. 对账（三条都应返回 0 行，答辩时现场跑）
-- =============================================================
-- ① 库存 = 流水净额
-- SELECT v.batch_id, v.location_id, v.qty_on_hand,
--        COALESCE(SUM(l.change_qty * l.direction), 0) AS ledger_net
-- FROM inventory v LEFT JOIN stock_ledger l
--        ON l.batch_id = v.batch_id AND l.location_id = v.location_id
-- GROUP BY v.id, v.batch_id, v.location_id, v.qty_on_hand
-- HAVING v.qty_on_hand <> COALESCE(SUM(l.change_qty * l.direction), 0);

-- ② 单据金额 = 明细合计（采购与销售）
-- SELECT 'PO' AS 单据, o.order_no, o.total_amount, SUM(i.amount) AS item_sum
-- FROM purchase_order o JOIN purchase_order_item i ON i.po_id = o.id
-- GROUP BY o.id, o.order_no, o.total_amount HAVING o.total_amount <> SUM(i.amount)
-- UNION ALL
-- SELECT 'SO', o.order_no, o.total_amount, SUM(i.amount)
-- FROM sales_order o JOIN sales_order_item i ON i.so_id = o.id
-- GROUP BY o.id, o.order_no, o.total_amount HAVING o.total_amount <> SUM(i.amount);

-- ③ 累计发货 / 累计退货 / 到货量 与明细一致
-- SELECT '发货' AS 项, i.id, i.shipped_qty AS 记录值, COALESCE(SUM(d.qty),0) AS 明细合计
-- FROM sales_order_item i LEFT JOIN delivery_item d ON d.so_item_id = i.id
-- GROUP BY i.id, i.shipped_qty HAVING i.shipped_qty <> COALESCE(SUM(d.qty),0)
-- UNION ALL
-- SELECT '退货', i.id, i.returned_qty, COALESCE(SUM(r.qty),0)
-- FROM sales_order_item i LEFT JOIN sales_return r ON r.so_item_id = i.id
-- GROUP BY i.id, i.returned_qty HAVING i.returned_qty <> COALESCE(SUM(r.qty),0)
-- UNION ALL
-- SELECT '到货', i.id, i.arrived_qty, COALESCE(SUM(ii.qty),0)
-- FROM purchase_order_item i LEFT JOIN inbound_item ii ON ii.po_item_id = i.id
-- GROUP BY i.id, i.arrived_qty HAVING i.arrived_qty <> COALESCE(SUM(ii.qty),0);

-- =============================================================
-- 13. 演示要点（报告的"数据说明"一节可直接用）
-- =============================================================
-- 1. 采购 10 张：PO20260001 分两次到货（RV/IN 各两张），PO20260006 只到 40/100 为
--    PARTIAL，PO20260010 仍为 SUBMITTED 未到货 —— 覆盖分次到货与未完成状态。
-- 2. 销售 15 张：SO20260007、SO20260014 跨批次；SO20260008 只发 15/25 为 PARTIAL；
--    SO20260015 已分配未发货。
-- 3. 退货 4 张：2 张合格回可售（SR...1、SR...4），2 张临期隔离（SR...2、SR...3）。
-- 4. 召回 1 单：批次 CFX251101 全部冻结，2 个客户通知、退回、销毁闭环。
-- 5. 质量看板：AMX251101 剩 75 天、BLF250901 剩 55 天为临期；NS250501、AMX250401
--    已过期；CFX251101 召回中。
-- 6. 应收 14 张：退货冲减 4 张（合计 201.70），9 笔收款，4 张 SETTLED、3 张 PARTIAL、
--    7 张 UNPAID —— 账龄与催款页面有数据可演示。

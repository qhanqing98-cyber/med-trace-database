-- =============================================================
-- 模拟数据（可重复执行；日期基于 CURDATE() 生成，长期可用）
-- 依赖：先执行 db/schema.sql
-- 覆盖场景：正常/临期/过期/待检/召回批次，分次入库、多客户销售、
--           退货待检与合格回库、召回通知/退回/销毁、应收实收
-- 登录口令统一为 123456（bcrypt 散列）
-- =============================================================

USE med_trace;
SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

TRUNCATE TABLE price_change_log;
TRUNCATE TABLE audit_log;
TRUNCATE TABLE receipt;
TRUNCATE TABLE receivable;
TRUNCATE TABLE recall_disposal;
TRUNCATE TABLE recall_return;
TRUNCATE TABLE recall_notice;
TRUNCATE TABLE recall;
TRUNCATE TABLE return_inspection;
TRUNCATE TABLE sales_return;
TRUNCATE TABLE delivery_item;
TRUNCATE TABLE delivery;
TRUNCATE TABLE sales_order_item;
TRUNCATE TABLE sales_order;
TRUNCATE TABLE stock_adjust;
TRUNCATE TABLE stock_ledger;
TRUNCATE TABLE inventory;
TRUNCATE TABLE inbound_item;
TRUNCATE TABLE inbound;
TRUNCATE TABLE arrival;
TRUNCATE TABLE purchase_order_item;
TRUNCATE TABLE purchase_order;
TRUNCATE TABLE batch;
TRUNCATE TABLE location;
TRUNCATE TABLE warehouse;
TRUNCATE TABLE drug_pack;
TRUNCATE TABLE drug;
TRUNCATE TABLE customer;
TRUNCATE TABLE supplier;
TRUNCATE TABLE sys_config;
TRUNCATE TABLE sys_user;

SET FOREIGN_KEY_CHECKS = 1;

-- ---------- 配置 ----------
INSERT INTO sys_config (config_key, config_value, remark) VALUES
('expiring_days', '90', '临期阈值：距有效期天数 ≤ 该值即为临期'),
('sale_on_expiry_day', '1', '有效期当天是否可售：1 可售 0 不可售'),
('return_restock_min_days', '90', '退货质检合格回可售要求剩余有效期天数'),
('order_no_prefix_purchase', 'PO', '采购单号前缀'),
('order_no_prefix_sales', 'SO', '销售单号前缀');

-- ---------- 用户（口令 123456） ----------
INSERT INTO sys_user (id, username, password_hash, real_name, role_code, status) VALUES
(1, 'admin',     '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '系统管理员', 'ADMIN',     1),
(2, 'caigou',    '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '赵采购',     'PURCHASER', 1),
(3, 'cangku',    '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '钱仓管',     'WAREHOUSE', 1),
(4, 'xiaoshou',  '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '孙销售',     'SALES',     1),
(5, 'zhijian',   '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '李质检',     'QA',        1),
(6, 'xiaoshou2', '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '周销售',     'SALES',     1);

-- ---------- 供应商 ----------
INSERT INTO supplier (id, code, name, contact, phone, address) VALUES
(1, 'SUP001', '华北医药集团',     '王经理', '010-88001001', '北京市朝阳区建国路 88 号'),
(2, 'SUP002', '康泰药业股份',     '刘经理', '0311-86002002', '石家庄市高新区药谷路 12 号'),
(3, 'SUP003', '华仁医疗用品',     '陈经理', '021-66003003', '上海市浦东新区张江路 66 号'),
(4, 'SUP004', '济世中药饮片',     '杨经理', '028-87004004', '成都市武侯区科华路 9 号'),
(5, 'SUP005', '泰康生物制药',     '黄经理', '027-88005005', '武汉市东湖高新区光谷大道 18 号'),
(6, 'SUP006', '恒瑞供应链',       '徐经理', '0512-66006006', '苏州市工业园区星湖街 21 号');

-- ---------- 客户 ----------
INSERT INTO customer (id, code, name, contact, phone, address, settle_type) VALUES
(1, 'CUS001', '市第一人民医院',   '张主任', '010-77001001', '北京市西城区复兴门内大街 1 号', 'CREDIT'),
(2, 'CUS002', '仁和连锁药房',     '李店长', '010-77002002', '北京市海淀区中关村大街 5 号',   'CREDIT'),
(3, 'CUS003', '康宁社区诊所',     '赵医生', '010-77003003', '北京市丰台区方庄路 33 号',      'CASH'),
(4, 'CUS004', '华康医药公司',     '孙经理', '010-77004004', '北京市朝阳区望京路 12 号',      'CREDIT'),
(5, 'CUS005', '阳光养老中心',     '周院长', '010-77005005', '北京市昌平区回龙观大街 6 号',   'CREDIT'),
(6, 'CUS006', '百姓大药房',       '吴店长', '010-77006006', '北京市通州区新华大街 8 号',     'CASH'),
(7, 'CUS007', '中康体检中心',     '郑主任', '010-77007007', '北京市石景山区鲁谷路 2 号',     'CREDIT'),
(8, 'CUS008', '惠民卫生院',       '冯院长', '010-77008008', '北京市大兴区黄村西大街 15 号',  'CREDIT');

-- ---------- 药品与包装 ----------
INSERT INTO drug (id, code, generic_name, trade_name, spec, dosage_form, manufacturer, base_unit, storage_condition, is_prescription) VALUES
(1,  'D001', '阿莫西林胶囊',       '阿莫仙',   '0.25g*24粒/盒',    '胶囊剂', '华北制药',       '盒', '常温',   1),
(2,  'D002', '布洛芬缓释胶囊',     '芬必得',   '0.3g*20粒/盒',     '胶囊剂', '中美史克',       '盒', '常温',   0),
(3,  'D003', '阿奇霉素分散片',     '希舒美',   '0.25g*6片/盒',     '片剂',   '辉瑞制药',       '盒', '常温',   1),
(4,  'D004', '头孢克肟颗粒',       '世福素',   '50mg*6袋/盒',      '颗粒剂', '白云山制药',     '盒', '阴凉',   1),
(5,  'D005', '氯化钠注射液',       '生理盐水', '250ml/瓶',         '注射剂', '华仁医疗',       '瓶', '阴凉',   1),
(6,  'D006', '葡萄糖注射液',       'GS5%',     '5% 500ml/瓶',      '注射剂', '华仁医疗',       '瓶', '阴凉',   1),
(7,  'D007', '复方甘草片',         NULL,       '100片/瓶',         '片剂',   '济世中药',       '瓶', '常温',   0),
(8,  'D008', '蒙脱石散',           '思密达',   '3g*10袋/盒',       '散剂',   '博福益普生',     '盒', '常温',   0),
(9,  'D009', '维生素C片',          '维C',      '100mg*100片/瓶',   '片剂',   '恒瑞制药',       '瓶', '常温',   0),
(10, 'D010', '奥美拉唑肠溶胶囊',   '洛赛克',   '20mg*14粒/盒',     '胶囊剂', '阿斯利康',       '盒', '常温',   1),
(11, 'D011', '连花清瘟胶囊',       NULL,       '0.35g*24粒/盒',    '胶囊剂', '以岭药业',       '盒', '常温',   0),
(12, 'D012', '布地奈德吸入气雾剂', '普米克',   '200揿/支',         '气雾剂', '阿斯利康',       '支', '阴凉',   1);

INSERT INTO drug_pack (drug_id, pack_unit, factor, is_purchase_default) VALUES
(1, '盒', 1, 1), (1, '箱', 200, 0),
(2, '盒', 1, 1), (2, '箱', 200, 0),
(3, '盒', 1, 1), (3, '箱', 200, 0),
(4, '盒', 1, 1), (4, '箱', 120, 0),
(5, '瓶', 1, 1), (5, '箱', 20, 0),
(6, '瓶', 1, 1), (6, '箱', 20, 0),
(7, '瓶', 1, 1), (7, '箱', 60, 0),
(8, '盒', 1, 1), (8, '箱', 100, 0),
(9, '瓶', 1, 1), (9, '箱', 100, 0),
(10, '盒', 1, 1), (10, '箱', 100, 0),
(11, '盒', 1, 1), (11, '箱', 60, 0),
(12, '支', 1, 1), (12, '盒', 1, 0);

-- ---------- 仓库与库位 ----------
INSERT INTO warehouse (id, code, name, wtype) VALUES
(1, 'WH01', '主仓',         'MAIN'),
(2, 'WH02', '退货隔离仓',   'QUARANTINE');

INSERT INTO location (id, warehouse_id, code, name) VALUES
(1, 1, 'A-01', '主仓常温一区'),
(2, 1, 'A-02', '主仓常温二区'),
(3, 1, 'A-03', '主仓阴凉区'),
(4, 1, 'A-04', '主仓阴凉二区'),
(5, 1, 'A-05', '主仓待检区'),
(6, 1, 'A-06', '主仓退货区'),
(7, 2, 'B-01', '隔离待处置区'),
(8, 2, 'B-02', '召回退回区'),
(9, 2, 'B-03', '销毁待办区');

-- ---------- 批次 ----------
INSERT INTO batch (id, drug_id, batch_no, production_date, expiry_date, supplier_id, unit_cost, status, first_inbound_at) VALUES
(1,  1,  'AMX20250101', DATE_SUB(CURDATE(), INTERVAL 120 DAY), DATE_ADD(CURDATE(), INTERVAL 700 DAY), 1, 8.5000,  'NORMAL',     DATE_SUB(NOW(), INTERVAL 120 DAY)),
(2,  1,  'AMX20250615', DATE_SUB(CURDATE(), INTERVAL 60 DAY),  DATE_ADD(CURDATE(), INTERVAL 25 DAY),  1, 8.8000,  'NORMAL',     DATE_SUB(NOW(), INTERVAL 60 DAY)),
(3,  2,  'BLF20240301', DATE_SUB(CURDATE(), INTERVAL 500 DAY), DATE_SUB(CURDATE(), INTERVAL 20 DAY),  1, 6.2000,  'EXPIRED',    DATE_SUB(NOW(), INTERVAL 500 DAY)),
(4,  3,  'AZM20250210', DATE_SUB(CURDATE(), INTERVAL 90 DAY),  DATE_ADD(CURDATE(), INTERVAL 500 DAY), 2, 22.0000, 'NORMAL',     DATE_SUB(NOW(), INTERVAL 90 DAY)),
(5,  4,  'CFX20250318', DATE_SUB(CURDATE(), INTERVAL 45 DAY),  DATE_ADD(CURDATE(), INTERVAL 420 DAY), 2, 7.5000,  'QUARANTINE', DATE_SUB(NOW(), INTERVAL 45 DAY)),
(6,  5,  'NS20250707',  DATE_SUB(CURDATE(), INTERVAL 80 DAY),  DATE_ADD(CURDATE(), INTERVAL 365 DAY), 3, 3.2000,  'NORMAL',     DATE_SUB(NOW(), INTERVAL 80 DAY)),
(7,  6,  'GS20250808',  DATE_SUB(CURDATE(), INTERVAL 70 DAY),  DATE_ADD(CURDATE(), INTERVAL 330 DAY), 3, 2.8000,  'NORMAL',     DATE_SUB(NOW(), INTERVAL 70 DAY)),
(8,  7,  'GCF20250919', DATE_SUB(CURDATE(), INTERVAL 300 DAY), DATE_ADD(CURDATE(), INTERVAL 60 DAY),  4, 5.5000,  'NORMAL',     DATE_SUB(NOW(), INTERVAL 300 DAY)),
(9,  8,  'SMD20251010', DATE_SUB(CURDATE(), INTERVAL 40 DAY),  DATE_ADD(CURDATE(), INTERVAL 400 DAY), 5, 9.0000,  'RECALLED',   DATE_SUB(NOW(), INTERVAL 40 DAY)),
(10, 9,  'VC20251111',  DATE_SUB(CURDATE(), INTERVAL 30 DAY),  DATE_ADD(CURDATE(), INTERVAL 300 DAY), 6, 12.0000, 'NORMAL',     DATE_SUB(NOW(), INTERVAL 30 DAY)),
(11, 10, 'OME20251212', DATE_SUB(CURDATE(), INTERVAL 25 DAY),  DATE_ADD(CURDATE(), INTERVAL 360 DAY), 2, 15.5000, 'NORMAL',     DATE_SUB(NOW(), INTERVAL 25 DAY)),
(12, 11, 'LH20251220',  DATE_SUB(CURDATE(), INTERVAL 20 DAY),  DATE_ADD(CURDATE(), INTERVAL 45 DAY),  5, 18.0000, 'NORMAL',     DATE_SUB(NOW(), INTERVAL 20 DAY));

-- ---------- 采购订单 ----------
INSERT INTO purchase_order (id, order_no, supplier_id, status, total_amount, remark, created_by, created_at) VALUES
(1, 'PO20260101', 1, 'RECEIVED', 4295.00,  '阿莫西林两个批次',      2, DATE_SUB(NOW(), INTERVAL 130 DAY)),
(2, 'PO20260102', 1, 'RECEIVED', 620.00,   '布洛芬补货',            2, DATE_SUB(NOW(), INTERVAL 510 DAY)),
(3, 'PO20260103', 2, 'RECEIVED', 11000.00, '阿奇霉素批量采购',      2, DATE_SUB(NOW(), INTERVAL 95 DAY)),
(4, 'PO20260104', 2, 'RECEIVED', 375.00,   '头孢克肟小批试销',      2, DATE_SUB(NOW(), INTERVAL 50 DAY)),
(5, 'PO20260105', 3, 'RECEIVED', 2344.00,  '大输液采购',            2, DATE_SUB(NOW(), INTERVAL 85 DAY)),
(6, 'PO20260106', 4, 'RECEIVED', 330.00,   '复方甘草片',            2, DATE_SUB(NOW(), INTERVAL 305 DAY)),
(7, 'PO20260107', 5, 'RECEIVED', 3420.00,  '蒙脱石散与连花清瘟',    2, DATE_SUB(NOW(), INTERVAL 45 DAY)),
(8, 'PO20260108', 6, 'RECEIVED', 8400.00,  '维生素C大单',           2, DATE_SUB(NOW(), INTERVAL 35 DAY)),
(9, 'PO20260109', 2, 'RECEIVED', 3720.00,  '奥美拉唑补货',          2, DATE_SUB(NOW(), INTERVAL 30 DAY));

INSERT INTO purchase_order_item (id, po_id, drug_id, drug_name, drug_spec, base_unit, pack_unit, factor, qty, unit_price, unit_cost, amount, arrived_qty, remark) VALUES
(1,  1, 1,  '阿莫西林胶囊',   '0.25g*24粒/盒', '盒', '盒', 1, 350.000, 8.5000,  8.5000,  2975.00,  350.000, NULL),
(2,  1, 1,  '阿莫西林胶囊',   '0.25g*24粒/盒', '盒', '盒', 1, 150.000, 8.8000,  8.8000,  1320.00,  150.000, '新批次'),
(3,  2, 2,  '布洛芬缓释胶囊', '0.3g*20粒/盒',  '盒', '盒', 1, 100.000, 6.2000,  6.2000,  620.00,   100.000, NULL),
(4,  3, 3,  '阿奇霉素分散片', '0.25g*6片/盒',  '盒', '盒', 1, 500.000, 22.0000, 22.0000, 11000.00, 500.000, NULL),
(5,  4, 4,  '头孢克肟颗粒',   '50mg*6袋/盒',   '盒', '盒', 1, 50.000,  7.5000,  7.5000,  375.00,   50.000,  NULL),
(6,  5, 5,  '氯化钠注射液',   '250ml/瓶',      '瓶', '瓶', 1, 400.000, 3.2000,  3.2000,  1280.00,  400.000, NULL),
(7,  5, 6,  '葡萄糖注射液',   '5% 500ml/瓶',   '瓶', '瓶', 1, 380.000, 2.8000,  2.8000,  1064.00,  380.000, NULL),
(8,  6, 7,  '复方甘草片',     '100片/瓶',      '瓶', '瓶', 1, 60.000,  5.5000,  5.5000,  330.00,   60.000,  NULL),
(9,  7, 8,  '蒙脱石散',       '3g*10袋/盒',    '盒', '盒', 1, 200.000, 9.0000,  9.0000,  1800.00,  200.000, NULL),
(10, 8, 9,  '维生素C片',      '100mg*100片/瓶','瓶', '瓶', 1, 700.000, 12.0000, 12.0000, 8400.00,  700.000, NULL),
(11, 9, 10, '奥美拉唑肠溶胶囊','20mg*14粒/盒', '盒', '盒', 1, 240.000, 15.5000, 15.5000, 3720.00,  240.000, NULL),
(12, 7, 11, '连花清瘟胶囊',   '0.35g*24粒/盒', '盒', '盒', 1, 90.000,  18.0000, 18.0000, 1620.00,  90.000,  NULL);

-- ---------- 到货与验收 ----------
INSERT INTO arrival (id, arrival_no, po_id, arrived_at, status, created_by, remark) VALUES
(1, 'AR20260101', 1, DATE_SUB(NOW(), INTERVAL 120 DAY), 'INSPECTED', 2, '整单一次到货'),
(2, 'AR20260102', 2, DATE_SUB(NOW(), INTERVAL 500 DAY), 'INSPECTED', 2, NULL),
(3, 'AR20260103', 3, DATE_SUB(NOW(), INTERVAL 90 DAY),  'INSPECTED', 2, NULL),
(4, 'AR20260104', 4, DATE_SUB(NOW(), INTERVAL 45 DAY),  'INSPECTED', 2, '外包装受潮'),
(5, 'AR20260105', 5, DATE_SUB(NOW(), INTERVAL 80 DAY),  'INSPECTED', 2, NULL),
(6, 'AR20260106', 6, DATE_SUB(NOW(), INTERVAL 300 DAY), 'INSPECTED', 2, NULL),
(7, 'AR20260107', 7, DATE_SUB(NOW(), INTERVAL 40 DAY),  'INSPECTED', 2, NULL),
(8, 'AR20260108', 8, DATE_SUB(NOW(), INTERVAL 30 DAY),  'INSPECTED', 2, NULL),
(9, 'AR20260109', 9, DATE_SUB(NOW(), INTERVAL 25 DAY),  'INSPECTED', 2, NULL);

INSERT INTO inbound (id, inbound_no, arrival_id, warehouse_id, status, created_by, confirmed_by, confirmed_at, remark) VALUES
(1, 'IN20260101', 1, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 120 DAY), '分两个库位存放'),
(2, 'IN20260102', 2, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 500 DAY), NULL),
(3, 'IN20260103', 3, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 90 DAY),  NULL),
(4, 'IN20260104', 4, 2, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 45 DAY),  '包装破损，验收入隔离'),
(5, 'IN20260105', 5, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 80 DAY),  NULL),
(6, 'IN20260106', 6, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 300 DAY), NULL),
(7, 'IN20260107', 7, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 40 DAY),  NULL),
(8, 'IN20260108', 8, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 30 DAY),  NULL),
(9, 'IN20260109', 9, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 25 DAY),  NULL);

INSERT INTO inbound_item (id, inbound_id, po_item_id, batch_id, location_id, qty, unit_cost, qc_result, remark) VALUES
(1,  1, 1,  1,  1, 250.000, 8.5000,  'PASS', NULL),
(2,  1, 1,  1,  2, 100.000, 8.5000,  'PASS', '分库位存放'),
(3,  1, 2,  2,  1, 150.000, 8.8000,  'PASS', NULL),
(4,  2, 3,  3,  3, 100.000, 6.2000,  'PASS', NULL),
(5,  3, 4,  4,  1, 500.000, 22.0000, 'PASS', NULL),
(6,  4, 5,  5,  7, 50.000,  7.5000,  'FAIL', '外包装受潮，隔离待检'),
(7,  5, 6,  6,  2, 400.000, 3.2000,  'PASS', NULL),
(8,  5, 7,  7,  2, 380.000, 2.8000,  'PASS', NULL),
(9,  6, 8,  8,  1, 60.000,  5.5000,  'PASS', NULL),
(10, 7, 9,  9,  3, 200.000, 9.0000,  'PASS', NULL),
(11, 7, 12, 12, 2, 90.000,  18.0000, 'PASS', NULL),
(12, 8, 10, 10, 1, 700.000, 12.0000, 'PASS', NULL),
(13, 9, 11, 11, 4, 240.000, 15.5000, 'PASS', NULL);

-- ---------- 库存（qty_on_hand = qty_available + qty_frozen） ----------
INSERT INTO inventory (batch_id, location_id, qty_on_hand, qty_available, qty_frozen) VALUES
(1,  1, 220.000, 220.000, 0.000),
(1,  2, 100.000, 100.000, 0.000),
(2,  1, 130.000, 120.000, 10.000),
(3,  3, 100.000, 0.000,   100.000),
(4,  1, 400.000, 400.000, 0.000),
(5,  7, 50.000,  0.000,   50.000),
(6,  2, 400.000, 400.000, 0.000),
(7,  2, 380.000, 380.000, 0.000),
(8,  1, 60.000,  60.000,  0.000),
(9,  3, 160.000, 0.000,   160.000),
(9,  7, 0.000,   0.000,   0.000),
(10, 1, 700.000, 700.000, 0.000),
(11, 4, 240.000, 240.000, 0.000),
(12, 2, 90.000,  90.000,  0.000);

-- ---------- 库存流水 ----------
INSERT INTO stock_ledger (ledger_no, biz_type, biz_no, biz_item_id, batch_id, location_id, direction, change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at) VALUES
('LG20260001', 'PURCHASE_IN', 'IN20260101', 1,  1,  1, 1,  250.000, 250.000, 8.5000,  3, 'PIN:IN20260101:1:1',   '验收入库', DATE_SUB(NOW(), INTERVAL 120 DAY)),
('LG20260002', 'PURCHASE_IN', 'IN20260101', 2,  1,  2, 1,  100.000, 100.000, 8.5000,  3, 'PIN:IN20260101:2:2',   '验收入库', DATE_SUB(NOW(), INTERVAL 120 DAY)),
('LG20260003', 'PURCHASE_IN', 'IN20260101', 3,  2,  1, 1,  150.000, 150.000, 8.8000,  3, 'PIN:IN20260101:3:1',   '验收入库', DATE_SUB(NOW(), INTERVAL 60 DAY)),
('LG20260004', 'PURCHASE_IN', 'IN20260102', 4,  3,  3, 1,  100.000, 100.000, 6.2000,  3, 'PIN:IN20260102:4:3',   '验收入库', DATE_SUB(NOW(), INTERVAL 500 DAY)),
('LG20260005', 'PURCHASE_IN', 'IN20260103', 5,  4,  1, 1,  500.000, 500.000, 22.0000, 3, 'PIN:IN20260103:5:1',   '验收入库', DATE_SUB(NOW(), INTERVAL 90 DAY)),
('LG20260006', 'PURCHASE_IN', 'IN20260104', 6,  5,  7, 1,  50.000,  50.000,  7.5000,  3, 'PIN:IN20260104:6:7',   '验收不合格入隔离', DATE_SUB(NOW(), INTERVAL 45 DAY)),
('LG20260007', 'PURCHASE_IN', 'IN20260105', 7,  6,  2, 1,  400.000, 400.000, 3.2000,  3, 'PIN:IN20260105:7:2',   '验收入库', DATE_SUB(NOW(), INTERVAL 80 DAY)),
('LG20260008', 'PURCHASE_IN', 'IN20260105', 8,  7,  2, 1,  380.000, 380.000, 2.8000,  3, 'PIN:IN20260105:8:2',   '验收入库', DATE_SUB(NOW(), INTERVAL 70 DAY)),
('LG20260009', 'PURCHASE_IN', 'IN20260106', 9,  8,  1, 1,  60.000,  60.000,  5.5000,  3, 'PIN:IN20260106:9:1',   '验收入库', DATE_SUB(NOW(), INTERVAL 300 DAY)),
('LG20260010', 'PURCHASE_IN', 'IN20260107', 10, 9,  3, 1,  200.000, 200.000, 9.0000,  3, 'PIN:IN20260107:10:3',  '验收入库', DATE_SUB(NOW(), INTERVAL 40 DAY)),
('LG20260011', 'PURCHASE_IN', 'IN20260107', 11, 12, 2, 1,  90.000,  90.000,  18.0000, 3, 'PIN:IN20260107:11:2',  '验收入库', DATE_SUB(NOW(), INTERVAL 20 DAY)),
('LG20260012', 'PURCHASE_IN', 'IN20260108', 12, 10, 1, 1,  700.000, 700.000, 12.0000, 3, 'PIN:IN20260108:12:1',  '验收入库', DATE_SUB(NOW(), INTERVAL 30 DAY)),
('LG20260013', 'PURCHASE_IN', 'IN20260109', 13, 11, 4, 1,  240.000, 240.000, 15.5000, 3, 'PIN:IN20260109:13:4',  '验收入库', DATE_SUB(NOW(), INTERVAL 25 DAY)),
('LG20260014', 'SALE_OUT',    'DL20260101', 1,  1,  1, -1, 50.000,  200.000, 8.5000,  3, 'OUT:DL20260101:1',     '销售出库', DATE_SUB(NOW(), INTERVAL 20 DAY)),
('LG20260015', 'SALE_OUT',    'DL20260101', 2,  2,  1, -1, 30.000,  120.000, 8.8000,  3, 'OUT:DL20260101:2',     '销售出库', DATE_SUB(NOW(), INTERVAL 20 DAY)),
('LG20260016', 'SALE_OUT',    'DL20260102', 3,  9,  3, -1, 30.000,  170.000, 9.0000,  3, 'OUT:DL20260102:3',     '销售出库', DATE_SUB(NOW(), INTERVAL 15 DAY)),
('LG20260017', 'SALE_OUT',    'DL20260103', 4,  4,  1, -1, 100.000, 400.000, 22.0000, 3, 'OUT:DL20260103:4',     '销售出库', DATE_SUB(NOW(), INTERVAL 10 DAY)),
('LG20260018', 'SALE_OUT',    'DL20260104', 5,  9,  3, -1, 10.000,  160.000, 9.0000,  3, 'OUT:DL20260104:5',     '销售出库', DATE_SUB(NOW(), INTERVAL 8 DAY)),
('LG20260019', 'EXPIRE',      'AUTO-EXPIRE', NULL, 3, 3, 0, 100.000, 100.000, 6.2000, NULL, 'EXPIRE:3:3',        '过期自动冻结可售量', DATE_SUB(NOW(), INTERVAL 20 DAY)),
('LG20260020', 'RECALL_FREEZE','RC20260101', NULL, 9, 3, 0, 160.000, 160.000, 9.0000, 5, 'RECALL:RC20260101:9:3', '召回冻结可售量', DATE_SUB(NOW(), INTERVAL 5 DAY)),
('LG20260021', 'SALE_RETURN_IN','SR20260101', 1, 1, 1, 1, 20.000,  220.000, 8.5000,  3, 'RET:SR20260101:1',     '退货入库待检', DATE_SUB(NOW(), INTERVAL 3 DAY)),
('LG20260022', 'RETURN_RELEASE','SR20260101', 1, 1, 1, 0, 20.000,  220.000, 8.5000,  5, 'RETREL:SR20260101:1',  '质检合格回可售', DATE_SUB(NOW(), INTERVAL 2 DAY)),
('LG20260023', 'SALE_RETURN_IN','SR20260102', 2, 2, 1, 1, 10.000,  130.000, 8.8000,  3, 'RET:SR20260102:2',     '退货入库待检', DATE_SUB(NOW(), INTERVAL 1 DAY)),
('LG20260024', 'RECALL_RETURN_IN','RC20260101', NULL, 9, 7, 1, 10.000, 10.000,  9.0000,  3, 'RECALLRET:RC20260101:1', '客户召回退回入隔离', DATE_SUB(NOW(), INTERVAL 1 DAY)),
('LG20260025', 'RECALL_DISPOSE','RC20260101', NULL, 9, 7, -1, 10.000, 0.000,  9.0000,  5, 'RECALLDIS:RC20260101:1', '召回退回销毁', NOW());

-- ---------- 销售订单 ----------
INSERT INTO sales_order (id, order_no, customer_id, status, total_amount, remark, created_by, created_at) VALUES
(1, 'SO20260101', 1, 'SHIPPED', 784.00,  '常规补货',   4, DATE_SUB(NOW(), INTERVAL 25 DAY)),
(2, 'SO20260102', 2, 'SHIPPED', 450.00,  NULL,         4, DATE_SUB(NOW(), INTERVAL 16 DAY)),
(3, 'SO20260103', 4, 'SHIPPED', 2900.00, '季度采购',   6, DATE_SUB(NOW(), INTERVAL 12 DAY)),
(4, 'SO20260104', 5, 'SHIPPED', 150.00,  NULL,         4, DATE_SUB(NOW(), INTERVAL 9 DAY));

INSERT INTO sales_order_item (id, so_id, drug_id, batch_id, location_id, drug_name, drug_spec, base_unit, qty, unit_price, amount, shipped_qty, returned_qty) VALUES
(1, 1, 1, 1, 1, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒', 50.000,  9.8000,  490.00,  50.000,  20.000),
(2, 1, 1, 2, 1, '阿莫西林胶囊',   '0.25g*24粒/盒', '盒', 30.000,  9.8000,  294.00,  30.000,  10.000),
(3, 2, 8, 9, 3, '蒙脱石散',       '3g*10袋/盒',    '盒', 30.000,  15.0000, 450.00,  30.000,  0.000),
(4, 3, 3, 4, 1, '阿奇霉素分散片', '0.25g*6片/盒',  '盒', 100.000, 29.0000, 2900.00, 100.000, 0.000),
(5, 4, 8, 9, 3, '蒙脱石散',       '3g*10袋/盒',    '盒', 10.000,  15.0000, 150.00,  10.000,  0.000);

INSERT INTO delivery (id, delivery_no, so_id, status, operator_id, shipped_at, remark) VALUES
(1, 'DL20260101', 1, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL 20 DAY), '两批次分拣'),
(2, 'DL20260102', 2, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL 15 DAY), NULL),
(3, 'DL20260103', 3, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL 10 DAY), '整件发货'),
(4, 'DL20260104', 4, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL 8 DAY),  NULL);

INSERT INTO delivery_item (id, delivery_id, so_item_id, batch_id, location_id, qty, unit_cost) VALUES
(1, 1, 1, 1, 1, 50.000,  8.5000),
(2, 1, 2, 2, 1, 30.000,  8.8000),
(3, 2, 3, 9, 3, 30.000,  9.0000),
(4, 3, 4, 4, 1, 100.000, 22.0000),
(5, 4, 5, 9, 3, 10.000,  9.0000);

-- ---------- 退货与质检 ----------
INSERT INTO sales_return (id, return_no, so_id, so_item_id, customer_id, batch_id, location_id, qty, unit_price, amount, reason, status, created_by, created_at) VALUES
(1, 'SR20260101', 1, 1, 1, 1, 1, 20.000, 9.8000, 196.00, '客户备货过量，包装完好', 'PASSED',     4, DATE_SUB(NOW(), INTERVAL 3 DAY)),
(2, 'SR20260102', 1, 2, 1, 2, 1, 10.000, 9.8000, 98.00,  '临期客户要求退货',       'PENDING_QC', 4, DATE_SUB(NOW(), INTERVAL 1 DAY));

INSERT INTO return_inspection (return_id, inspector_id, result, conclusion, inspected_at) VALUES
(1, 5, 'PASS', '包装完整、批号一致、剩余有效期 700 天，可回可售', DATE_SUB(NOW(), INTERVAL 2 DAY));

-- ---------- 召回 ----------
INSERT INTO recall (id, recall_no, batch_id, reason, level, status, created_by, created_at) VALUES
(1, 'RC20260101', 9, '供应商反馈该批号溶出度偏差，启动二级召回', 'B', 'RETURNING', 5, DATE_SUB(NOW(), INTERVAL 6 DAY));

INSERT INTO recall_notice (id, recall_id, customer_id, notified_qty, notified_at, confirm_status) VALUES
(1, 1, 2, 30.000, DATE_SUB(NOW(), INTERVAL 5 DAY), 'NOTIFIED'),
(2, 1, 5, 10.000, DATE_SUB(NOW(), INTERVAL 5 DAY), 'RETURNED');

INSERT INTO recall_return (id, recall_id, notice_id, customer_id, qty, location_id, received_at, disposed_qty, status) VALUES
(1, 1, 2, 5, 10.000, 7, DATE_SUB(NOW(), INTERVAL 1 DAY), 10.000, 'DISPOSED');

INSERT INTO recall_disposal (id, recall_id, return_id, method, qty, operator_id, disposed_at) VALUES
(1, 1, 1, 'DESTROY', 10.000, 5, NOW());

-- ---------- 应收与实收 ----------
INSERT INTO receivable (id, receivable_no, customer_id, source_type, source_id, amount, received_amount, status, created_at) VALUES
(1, 'RCV20260101', 1, 'SALES',  1, 784.00,  500.00, 'PARTIAL', DATE_SUB(NOW(), INTERVAL 20 DAY)),
(2, 'RCV20260102', 2, 'SALES',  2, 450.00,  450.00, 'CLOSED',  DATE_SUB(NOW(), INTERVAL 15 DAY)),
(3, 'RCV20260103', 4, 'SALES',  3, 2900.00, 0.00,   'OPEN',    DATE_SUB(NOW(), INTERVAL 10 DAY)),
(4, 'RCV20260104', 5, 'SALES',  4, 150.00,  150.00, 'CLOSED',  DATE_SUB(NOW(), INTERVAL 8 DAY)),
(5, 'RCV20260105', 1, 'RETURN', 1, 196.00,  0.00,   'OPEN',    DATE_SUB(NOW(), INTERVAL 3 DAY));

INSERT INTO receipt (id, receipt_no, receivable_id, amount, method, received_at, operator_id) VALUES
(1, 'RCT20260101', 1, 500.00, 'BANK', DATE_SUB(NOW(), INTERVAL 12 DAY), 4),
(2, 'RCT20260102', 2, 450.00, 'BANK', DATE_SUB(NOW(), INTERVAL 10 DAY), 4),
(3, 'RCT20260103', 4, 150.00, 'CASH', DATE_SUB(NOW(), INTERVAL 5 DAY),  4);

-- ---------- 审计与价格日志 ----------
INSERT INTO price_change_log (drug_id, field_name, old_value, new_value, changed_by, changed_at) VALUES
(1, 'purchase_price', '8.2000', '8.5000', 1, DATE_SUB(NOW(), INTERVAL 200 DAY)),
(1, 'sale_price',     '9.5000', '9.8000', 1, DATE_SUB(NOW(), INTERVAL 150 DAY)),
(8, 'trade_name',     '思密达散', '思密达',  1, DATE_SUB(NOW(), INTERVAL 100 DAY));

INSERT INTO audit_log (user_id, action, target_type, target_id, detail, ip, created_at) VALUES
(5, 'RECALL_INITIATE', 'batch', 9,  '发起批次 RC20260101 召回，级别 B', '192.168.1.15', DATE_SUB(NOW(), INTERVAL 6 DAY)),
(5, 'RETURN_RELEASE',  'sales_return', 1, '退货质检合格，回可售 20 盒', '192.168.1.15', DATE_SUB(NOW(), INTERVAL 2 DAY)),
(5, 'RECALL_DISPOSE',  'recall_return', 1, '销毁召回退回 10 盒', '192.168.1.15', NOW());

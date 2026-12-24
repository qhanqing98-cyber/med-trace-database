USE med_trace;

-- 视图不含数据，重复执行只需重建（DROP VIEW IF EXISTS 保证可重跑）
DROP VIEW IF EXISTS v_receivable_status;
DROP VIEW IF EXISTS v_drug_stock;
DROP VIEW IF EXISTS v_expiring_batch;
DROP VIEW IF EXISTS v_batch_stock;

-- =============================================================
-- 1. 批次库存：一行看懂"某批次现在还有多少、能不能卖、还有多久过期"
-- =============================================================
CREATE OR REPLACE VIEW v_batch_stock AS
SELECT b.id                                   AS batch_id,
       b.batch_no,
       d.id                                   AS drug_id,
       d.code                                 AS drug_code,
       d.generic_name,
       d.spec,
       d.base_unit,
       b.supplier_id,
       b.expiry_date,
       DATEDIFF(b.expiry_date, CURDATE())     AS days_left,
       b.status                               AS batch_status,
       COALESCE(SUM(i.qty_on_hand), 0.000)    AS qty_on_hand,
       COALESCE(SUM(i.qty_available), 0.000)  AS qty_available,
       COALESCE(SUM(i.qty_frozen), 0.000)     AS qty_frozen
FROM batch b
JOIN drug d      ON d.id = b.drug_id
LEFT JOIN inventory i ON i.batch_id = b.id
GROUP BY b.id, b.batch_no, d.id, d.code, d.generic_name, d.spec, d.base_unit,
         b.supplier_id, b.expiry_date, b.status;

-- =============================================================
-- 2. 临期批次：0 ~ 90 天内到期且仍有库存，按剩余天数升序（先处理的在前）
--    注意：这里直接查基表而不是过滤 v_batch_stock。因为 v_batch_stock 带 GROUP BY，
--    在外层用 days_left 过滤无法下推，会全表扫描；改成对 expiry_date 写范围条件，
--    就能命中 idx_batch_expiry(expiry_date, status)。
-- =============================================================
CREATE OR REPLACE VIEW v_expiring_batch AS
SELECT b.id                                   AS batch_id,
       b.batch_no,
       d.id                                   AS drug_id,
       d.code                                 AS drug_code,
       d.generic_name,
       d.spec,
       d.base_unit,
       b.expiry_date,
       DATEDIFF(b.expiry_date, CURDATE())     AS days_left,
       COALESCE(SUM(i.qty_on_hand), 0.000)    AS qty_on_hand,
       COALESCE(SUM(i.qty_available), 0.000)  AS qty_available,
       COALESCE(SUM(i.qty_frozen), 0.000)     AS qty_frozen
FROM batch b
JOIN drug d      ON d.id = b.drug_id
JOIN inventory i ON i.batch_id = b.id
WHERE b.status = 'NORMAL'
  AND b.expiry_date >= CURDATE()
  AND b.expiry_date <= DATE_ADD(CURDATE(), INTERVAL 90 DAY)
GROUP BY b.id, b.batch_no, d.id, d.code, d.generic_name, d.spec, d.base_unit, b.expiry_date
HAVING SUM(i.qty_on_hand) > 0;

-- =============================================================
-- 3. 药品库存：把批次汇总到品种级，看总库存与可售批次数量
-- =============================================================
CREATE OR REPLACE VIEW v_drug_stock AS
SELECT d.id          AS drug_id,
       d.code,
       d.generic_name,
       d.spec,
       d.base_unit,
       COALESCE(SUM(i.qty_on_hand), 0.000)   AS qty_on_hand,
       COALESCE(SUM(i.qty_available), 0.000) AS qty_available,
       COALESCE(SUM(i.qty_frozen), 0.000)    AS qty_frozen,
       COUNT(DISTINCT CASE WHEN i.qty_available > 0 THEN i.batch_id END) AS sellable_batch_cnt
FROM drug d
LEFT JOIN batch b     ON b.drug_id = d.id
LEFT JOIN inventory i ON i.batch_id = b.id
GROUP BY d.id, d.code, d.generic_name, d.spec, d.base_unit;

-- =============================================================
-- 4. 应收状态：按客户汇总应收、已收与未收（含无应收的客户，左连接）
-- =============================================================
CREATE OR REPLACE VIEW v_receivable_status AS
SELECT c.id                                        AS customer_id,
       c.code,
       c.name,
       c.settle_type,
       COUNT(r.id)                                 AS ar_cnt,
       COALESCE(SUM(r.amount), 0.00)               AS ar_total,
       COALESCE(SUM(r.received_amount), 0.00)      AS received_total,
       COALESCE(SUM(r.amount - r.received_amount), 0.00) AS outstanding,
       COALESCE(SUM(CASE WHEN r.status = 'UNPAID' THEN 1 ELSE 0 END), 0) AS unpaid_cnt
FROM customer c
LEFT JOIN receivable r ON r.customer_id = c.id AND r.status <> 'CANCELLED'
GROUP BY c.id, c.code, c.name, c.settle_type;

-- =============================================================
-- 5. 验收查询（可直接执行）
-- =============================================================
-- SELECT * FROM v_batch_stock ORDER BY days_left;
-- SELECT * FROM v_expiring_batch;
-- SELECT * FROM v_drug_stock;
-- SELECT * FROM v_receivable_status;

-- 对账①：批次库存视图的合计 = inventory 合计
-- SELECT (SELECT SUM(qty_on_hand) FROM v_batch_stock) AS 视图合计,
--        (SELECT SUM(qty_on_hand) FROM inventory)    AS 表合计;

-- 对账②：应收视图未收合计 = 应收表未收合计
-- SELECT (SELECT SUM(outstanding) FROM v_receivable_status) AS 视图未收,
--        (SELECT SUM(amount - received_amount) FROM receivable WHERE status <> 'CANCELLED') AS 表未收;

-- =============================================================
-- 6. 自检题参考答案
-- =============================================================
-- Q1 为什么把这些做成视图，而不是在 Java/Python 里拼查询？
--    这些口径（批次库存、临期、应收余额）会被多个页面和报表反复使用，写在
--    视图里只定义一次，任何调用方看到的都是同一口径，不会出现"库存页 310、
--    报表页 300"这种口径漂移；同时视图不落数据，不占存储、不会与基表不一致。
--
-- Q2 临期视图为什么不直接过滤 v_batch_stock？
--    因为 v_batch_stock 带 GROUP BY，MySQL 会先物化再过滤，外层条件（days_left）
--    下推不进去，数据量大时等于全表扫描 batch。所以临期视图改成直接查基表，把
--    条件写成 expiry_date 的范围（>= CURDATE() AND <= CURDATE()+90），这样能用上
--    idx_batch_expiry，days_left 只用于展示与排序。复用的前提是"能下推"，不能下推
--    时宁可重写一遍查询，也不要让报表在十万行上全表扫。
--
-- Q3 视图里的 DATEDIFF(expiry_date, CURDATE()) 是动态值，为什么可以放进视图？
--    视图本质是保存下来的 SELECT，每次查询都会重新执行，CURDATE() 取的是
--    查询当天的日期，所以"剩余天数"永远是最新的，不需要每天更新任务。
--    代价是这种列无法建索引，所以只用于展示与排序小结果集，不用于大数据
--    量的 WHERE 过滤（过滤条件仍写在 expiry_date 上，能用 idx_batch_expiry）。

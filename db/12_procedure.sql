USE med_trace;

DROP PROCEDURE IF EXISTS sp_expire_batches;
DROP PROCEDURE IF EXISTS sp_add_receipt;
DROP PROCEDURE IF EXISTS sp_stock_flow;

DELIMITER $$

-- =============================================================
-- 1. 过期冻结：把"已过有效期"批次的可售量全部转入冻结
--    口径：有效期当天仍可售，次日失效 → 判定 expiry_date < p_asof
--    幂等：转完可售为 0，重复执行不会再命中，不会二次写流水
-- =============================================================
CREATE PROCEDURE sp_expire_batches(IN p_asof DATE)
BEGIN
  DECLARE v_done   INT DEFAULT 0;
  DECLARE v_batch  BIGINT UNSIGNED;
  DECLARE v_loc    BIGINT UNSIGNED;
  DECLARE v_avail  DECIMAL(14,3);
  DECLARE v_onhand DECIMAL(14,3);
  DECLARE v_cost   DECIMAL(14,4);

  -- 只处理"正常"批次；已召回/隔离的批次由各自流程管理，避免状态被覆盖
  DECLARE cur CURSOR FOR
    SELECT i.batch_id, i.location_id, i.qty_available, i.qty_on_hand, b.unit_cost
    FROM inventory i
    JOIN batch b ON b.id = i.batch_id
    WHERE b.status = 'NORMAL'
      AND b.expiry_date < p_asof
      AND i.qty_available > 0
    ORDER BY i.batch_id, i.location_id;

  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  OPEN cur;
  loop_loc: LOOP
    FETCH cur INTO v_batch, v_loc, v_avail, v_onhand, v_cost;
    IF v_done = 1 THEN
      LEAVE loop_loc;
    END IF;

    UPDATE inventory
    SET qty_available = qty_available - v_avail,
        qty_frozen    = qty_frozen + v_avail,
        version       = version + 1
    WHERE batch_id = v_batch AND location_id = v_loc;

    INSERT INTO stock_ledger
    (ledger_no, biz_type, biz_no, batch_id, location_id, direction,
     change_qty, balance_after, unit_cost, operator_id, idem_key, remark)
    VALUES
    (CONCAT('LGEXP', DATE_FORMAT(NOW(), '%Y%m%d%H%i%s'), v_batch, v_loc),
     'EXPIRE', CONCAT('EXP:', p_asof), v_batch, v_loc, 0,
     v_avail, v_onhand, v_cost, NULL,
     CONCAT('EXP:', p_asof, ':', v_batch, ':', v_loc),
     '过期冻结（有效期次日失效）');
  END LOOP;
  CLOSE cur;

  UPDATE batch
  SET status = 'EXPIRED'
  WHERE status = 'NORMAL' AND expiry_date < p_asof;

  COMMIT;
END$$

-- =============================================================
-- 2. 收款登记：行锁 → 校验余额 → 写收款 → 回写应收状态，一个事务完成
--    并发两笔同时收款不会超收，因为 SELECT ... FOR UPDATE 把应收行锁住
-- =============================================================
CREATE PROCEDURE sp_add_receipt(
  IN p_receipt_no    VARCHAR(32),
  IN p_receivable_id BIGINT UNSIGNED,
  IN p_amount        DECIMAL(14,2),
  IN p_method        VARCHAR(20),
  IN p_operator_id   BIGINT UNSIGNED)
BEGIN
  DECLARE v_amount   DECIMAL(14,2);
  DECLARE v_received DECIMAL(14,2);
  DECLARE v_status   VARCHAR(20);

  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  IF p_amount <= 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '收款金额必须大于 0';
  END IF;

  START TRANSACTION;

  SELECT amount, received_amount, status
    INTO v_amount, v_received, v_status
  FROM receivable
  WHERE id = p_receivable_id
  FOR UPDATE;

  IF v_status = 'CANCELLED' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '应收单已作废，不能收款';
  END IF;

  IF p_amount > v_amount - v_received THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '收款金额超过应收余额';
  END IF;

  INSERT INTO receipt (receipt_no, receivable_id, amount, method, received_at, operator_id)
  VALUES (p_receipt_no, p_receivable_id, p_amount, p_method, NOW(), p_operator_id);

  -- 先算状态再改金额：status 用赋值前的 received_amount 判断
  UPDATE receivable
  SET status = CASE WHEN received_amount + p_amount = amount THEN 'SETTLED' ELSE 'PARTIAL' END,
      received_amount = received_amount + p_amount
  WHERE id = p_receivable_id;

  COMMIT;
END$$

-- =============================================================
-- 3. 收发存报表：按药品汇总区间内的入库、出库、调整与净变动
-- =============================================================
CREATE PROCEDURE sp_stock_flow(IN p_from DATETIME, IN p_to DATETIME)
BEGIN
  SELECT d.id AS drug_id,
         d.code,
         d.generic_name,
         d.base_unit,
         SUM(CASE WHEN l.biz_type IN ('PURCHASE_IN','SALE_RETURN_IN','RECALL_RETURN_IN')
                  THEN l.change_qty ELSE 0 END) AS in_qty,
         SUM(CASE WHEN l.biz_type IN ('SALE_OUT','RECALL_DISPOSE')
                  THEN l.change_qty ELSE 0 END) AS out_qty,
         SUM(CASE WHEN l.biz_type = 'ADJUST' THEN l.change_qty * l.direction ELSE 0 END) AS adjust_qty,
         SUM(l.change_qty * l.direction)          AS net_qty
  FROM stock_ledger l
  JOIN batch b ON b.id = l.batch_id
  JOIN drug d  ON d.id = b.drug_id
  WHERE l.created_at >= p_from AND l.created_at < p_to
  GROUP BY d.id, d.code, d.generic_name, d.base_unit
  ORDER BY d.id;
END$$

DELIMITER ;

-- =============================================================
-- 4. 演示：过期冻结
--    批次 A 3 天后到期：按"4 天后结账"跑一次，可售 20 → 冻结 20
--    批次 B 60 天后到期：保持正常，用来验证临期视图
--    （每段先清理，保证本文件可重复执行）
-- =============================================================
DELETE FROM stock_ledger WHERE batch_id IN (SELECT id FROM batch WHERE batch_no IN ('EXP20260101','EXP20260201'));
DELETE FROM inventory    WHERE batch_id IN (SELECT id FROM batch WHERE batch_no IN ('EXP20260101','EXP20260201'));
DELETE FROM batch        WHERE batch_no IN ('EXP20260101','EXP20260201');

INSERT INTO batch (drug_id, batch_no, production_date, expiry_date, supplier_id, unit_cost, status, first_inbound_at)
VALUES (2, 'EXP20260101', DATE_SUB(CURDATE(), INTERVAL 700 DAY), DATE_ADD(CURDATE(), INTERVAL 3 DAY),
        1, 6.2000, 'NORMAL', DATE_SUB(NOW(), INTERVAL 700 DAY));
SET @bid = LAST_INSERT_ID();

INSERT INTO inventory (batch_id, location_id, qty_on_hand, qty_available, qty_frozen, version)
VALUES (@bid, 1, 20.000, 20.000, 0.000, 1);

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark)
VALUES (CONCAT('LGD', @bid), 'PURCHASE_IN', 'DEMO-IN', @bid, 1, 1, 20.000, 20.000, 6.2000, 2,
        CONCAT('DEMO:', @bid), '演示入库');

INSERT INTO batch (drug_id, batch_no, production_date, expiry_date, supplier_id, unit_cost, status, first_inbound_at)
VALUES (2, 'EXP20260201', DATE_SUB(CURDATE(), INTERVAL 640 DAY), DATE_ADD(CURDATE(), INTERVAL 60 DAY),
        1, 6.2000, 'NORMAL', DATE_SUB(NOW(), INTERVAL 640 DAY));
SET @bid2 = LAST_INSERT_ID();

INSERT INTO inventory (batch_id, location_id, qty_on_hand, qty_available, qty_frozen, version)
VALUES (@bid2, 1, 40.000, 40.000, 0.000, 1);

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark)
VALUES (CONCAT('LGD', @bid2), 'PURCHASE_IN', 'DEMO-IN', @bid2, 1, 1, 40.000, 40.000, 6.2000, 2,
        CONCAT('DEMO:', @bid2), '演示入库');

CALL sp_expire_batches(DATE_ADD(CURDATE(), INTERVAL 4 DAY));

-- 预期：qty_available = 0、qty_frozen = 20；批次 status = EXPIRED；多一条 direction = 0 的 EXPIRE 流水
SELECT i.batch_id, i.location_id, i.qty_on_hand, i.qty_available, i.qty_frozen, b.status
FROM inventory i JOIN batch b ON b.id = i.batch_id
WHERE i.batch_id = @bid;

-- 再跑一次不会有任何变化（幂等：可售已经是 0）
-- CALL sp_expire_batches(DATE_ADD(CURDATE(), INTERVAL 4 DAY));

-- =============================================================
-- 5. 演示：收款 + 状态回写
--    T10 已收 336（应收 637），这里用存储过程收尾款 301 → 结清
-- =============================================================
DELETE FROM receipt WHERE receipt_no = 'RC20260102';
UPDATE receivable SET received_amount = 336.00, status = 'PARTIAL' WHERE receivable_no = 'AR20260101';

CALL sp_add_receipt('RC20260102', 1, 301.00, 'TRANSFER', 1);

-- 预期：amount 637.00、received_amount 637.00、status SETTLED
SELECT receivable_no, amount, received_amount, status FROM receivable WHERE receivable_no = 'AR20260101';

-- 超收演示（会直接报错，想看效果手动放开）：
-- CALL sp_add_receipt('RC20260103', 1, 1.00, 'TRANSFER', 1);
-- ERROR 1644 (45000): 收款金额超过应收余额

-- 收发存演示：统计最近 200 天（区间左闭右开，p_to 给到下一秒，避免刚写入的流水被排除）
CALL sp_stock_flow(DATE_SUB(NOW(), INTERVAL 200 DAY), DATE_ADD(NOW(), INTERVAL 1 SECOND));

-- =============================================================
-- 6. 关键查询（答辩演示用，按需放开执行）
-- =============================================================
-- 6.1 FEFO 候选批次：先到期先出，只取正常且未过期、可售 > 0 的批次
-- SELECT b.id AS batch_id, b.batch_no, b.expiry_date,
--        DATEDIFF(b.expiry_date, CURDATE()) AS days_left,
--        SUM(i.qty_available) AS qty_available,
--        (SELECT l.code FROM inventory i2 JOIN location l ON l.id = i2.location_id
--          WHERE i2.batch_id = b.id AND i2.qty_available > 0
--          ORDER BY l.id LIMIT 1) AS first_location
-- FROM batch b
-- JOIN inventory i ON i.batch_id = b.id
-- WHERE b.drug_id = 1 AND b.status = 'NORMAL'
--   AND b.expiry_date >= CURDATE()
-- GROUP BY b.id, b.batch_no, b.expiry_date
-- HAVING SUM(i.qty_available) > 0
-- ORDER BY b.expiry_date, b.id;

-- 6.2 批次全链路追溯：供应商 → 入库 → 销售出库 → 退货 → 召回
-- SELECT '入库' AS 环节, s.name AS 对象, b.batch_no AS 单据, i.qty AS 数量, t.created_at AS 时间
-- FROM inbound_item i JOIN inbound h ON h.id = i.inbound_id JOIN batch b ON b.id = i.batch_id
-- JOIN supplier s ON s.id = b.supplier_id JOIN stock_ledger t ON t.biz_no = h.inbound_no AND t.batch_id = b.id
-- WHERE b.id = 1
-- UNION ALL
-- SELECT '销售', c.name, d.delivery_no, di.qty, d.shipped_at
-- FROM delivery_item di JOIN delivery d ON d.id = di.delivery_id
-- JOIN sales_order so ON so.id = d.so_id JOIN customer c ON c.id = so.customer_id
-- WHERE di.batch_id = 1
-- UNION ALL
-- SELECT '退货', c.name, r.return_no, r.qty, r.created_at
-- FROM sales_return r JOIN customer c ON c.id = r.customer_id
-- WHERE r.batch_id = 1
-- UNION ALL
-- SELECT '召回', '召回单', rc.recall_no, NULL, rc.created_at
-- FROM recall rc WHERE rc.batch_id = 1;

-- 6.3 库存对账：每个 (批次,库位) 的账面量必须等于流水净额
-- SELECT v.batch_id, v.location_id, v.qty_on_hand,
--        COALESCE(SUM(l.change_qty * l.direction), 0) AS ledger_net
-- FROM inventory v
-- LEFT JOIN stock_ledger l ON l.batch_id = v.batch_id AND l.location_id = v.location_id
-- GROUP BY v.id, v.batch_id, v.location_id, v.qty_on_hand
-- HAVING v.qty_on_hand <> COALESCE(SUM(l.change_qty * l.direction), 0);

-- 6.4 质量看板：临期、过期、隔离、召回四类风险清单
-- SELECT '临期' AS 风险, batch_no, generic_name, days_left, qty_on_hand FROM v_expiring_batch
-- UNION ALL
-- SELECT '过期', batch_no, generic_name, days_left, qty_on_hand
-- FROM v_batch_stock WHERE batch_status = 'EXPIRED' AND qty_on_hand > 0
-- UNION ALL
-- SELECT '隔离', batch_no, generic_name, days_left, qty_frozen
-- FROM v_batch_stock WHERE qty_frozen > 0
-- UNION ALL
-- SELECT '召回', b.batch_no, d.generic_name, DATEDIFF(b.expiry_date, CURDATE()), NULL
-- FROM recall r JOIN batch b ON b.id = r.batch_id JOIN drug d ON d.id = b.drug_id
-- WHERE r.status <> 'CLOSED';

-- =============================================================
-- 7. 自检题参考答案
-- =============================================================
-- Q1 过期冻结为什么要用存储过程 + 游标，而不是一条 UPDATE？
--    因为每个库位要写一条流水，且 balance_after 必须取该行变动后的账面量。
--    一条 UPDATE 能改数量，但无法给每行生成流水；游标逐行处理，才能"改一行、
--    记一条账"，保证流水与余额永远对得上。代价是逐行提交，数据量大时偏慢，
--    所以只用于每日批处理这种低频场景。
--
-- Q2 收款过程为什么必须先 SELECT ... FOR UPDATE？
--    两个出纳同时给同一张应收收尾款，若都先读余额、都判断"够收"，就会各写
--    一笔收款导致超收。加行锁后，第二个人必须等第一个人提交，读到的就是已
--    更新的余额，余额不足直接被拒。数据库的 CHECK 只兜底单行算术，管不了
--    "两个人同时读"这种事，必须在读取时就锁。
--
-- Q3 存储过程里的 SIGNAL 和数据库 CHECK 有什么区别？
--    CHECK 只能描述"单行内的算术/取值关系"，无法表达"余额是否够、状态是否
--    允许"这类跨表或需要先读后判的规则；SIGNAL 可以在过程里主动抛业务错误
--    （SQLSTATE 45000），把"收款超过余额"变成明确的中文提示抛给前端。
--    两者配合：过程负责业务规则与提示，CHECK 负责最后的物理防线。

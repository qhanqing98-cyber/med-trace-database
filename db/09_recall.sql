USE med_trace;

DROP TABLE IF EXISTS recall_notice;
DROP TABLE IF EXISTS recall;

-- 复位：撤销本文件上次执行对"共享表"（inventory / batch / stock_ledger）的影响，
-- 保证单独重复执行本文件不报错；首次执行时条件不成立，等于空操作。
DELETE FROM stock_ledger WHERE biz_no = 'RCL20260101';
UPDATE inventory
SET qty_available = qty_available + 120.000, qty_frozen = qty_frozen - 120.000, version = version + 1
WHERE batch_id = 2 AND location_id = 1 AND qty_frozen >= 120.000;
UPDATE batch SET status = 'NORMAL' WHERE id = 2 AND status = 'RECALLED';

-- =============================================================
-- 1. 召回单（按批次发起，一个批次同时只应有一个进行中的召回）
-- =============================================================
CREATE TABLE recall (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  recall_no  VARCHAR(32)     NOT NULL COMMENT '召回单号',
  batch_id   BIGINT UNSIGNED NOT NULL COMMENT '召回批次（召回的最小范围）',
  reason     VARCHAR(255)    NOT NULL COMMENT '召回原因（含量/杂质/留样考察等）',
  level      VARCHAR(10)     NOT NULL DEFAULT 'LEVEL3'
             COMMENT 'LEVEL1 一级(严重) / LEVEL2 二级 / LEVEL3 三级',
  status     VARCHAR(20)     NOT NULL DEFAULT 'INITIATED'
             COMMENT 'INITIATED 已发起 / NOTIFYING 通知中 / RETURNING 退回中 / CLOSED 已关闭 / CANCELLED 已取消',
  created_by BIGINT UNSIGNED NOT NULL COMMENT '发起人（质量管理员）',
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '发起时间',
  closed_at  DATETIME        DEFAULT NULL COMMENT '关闭时间',
  updated_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                             ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_recall_no (recall_no),
  KEY idx_recall_batch (batch_id, status),
  KEY idx_recall_status (status, created_at),
  KEY idx_recall_creator (created_by),
  CONSTRAINT fk_recall_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_recall_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT ck_recall_level CHECK (level IN ('LEVEL1','LEVEL2','LEVEL3')),
  CONSTRAINT ck_recall_status
    CHECK (status IN ('INITIATED','NOTIFYING','RETURNING','CLOSED','CANCELLED')),
  -- 关闭/取消必须有时间，进行中必须没有时间（避免"已关闭但查不到关闭时间"）
  CONSTRAINT ck_recall_closed CHECK (
    (status IN ('CLOSED','CANCELLED') AND closed_at IS NOT NULL)
    OR (status NOT IN ('CLOSED','CANCELLED') AND closed_at IS NULL)
  )
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '批次召回单';

-- =============================================================
-- 2. 召回通知单：一行承载"通知 → 客户退回 → 处置"三段
--    同一召回对同一客户只允许一条，重复发起靠唯一键拦住（幂等）
-- =============================================================
CREATE TABLE recall_notice (
  id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  recall_id          BIGINT UNSIGNED NOT NULL COMMENT '所属召回单',
  customer_id        BIGINT UNSIGNED NOT NULL COMMENT '被通知客户',
  notified_qty       DECIMAL(14,3)   NOT NULL COMMENT '通知数量 = 该客户该批次已购量',
  notified_at        DATETIME        NOT NULL COMMENT '通知时间',
  confirm_status     VARCHAR(20)     NOT NULL DEFAULT 'PENDING'
                     COMMENT 'PENDING 待确认 / CONFIRMED 已确认 / UNREACHABLE 无法联系',
  returned_qty       DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '实际退回数量',
  return_location_id BIGINT UNSIGNED DEFAULT NULL COMMENT '退回入库库位（隔离区）',
  returned_at        DATETIME        DEFAULT NULL COMMENT '退回登记时间',
  dispose_method     VARCHAR(20)     DEFAULT NULL
                     COMMENT 'DESTROY 销毁 / RETURN_SUPPLIER 退回供应商 / RELEASE 解除冻结',
  disposed_qty       DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '已处置数量',
  disposed_at        DATETIME        DEFAULT NULL COMMENT '处置时间',
  dispose_operator_id BIGINT UNSIGNED DEFAULT NULL COMMENT '处置人',
  remark             VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  created_at         DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at         DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                     ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_rn_recall_customer (recall_id, customer_id),
  KEY idx_rn_customer (customer_id, confirm_status),
  KEY idx_rn_location (return_location_id),
  KEY idx_rn_operator (dispose_operator_id),
  CONSTRAINT fk_rn_recall FOREIGN KEY (recall_id) REFERENCES recall (id) ON DELETE CASCADE,
  CONSTRAINT fk_rn_customer FOREIGN KEY (customer_id) REFERENCES customer (id),
  CONSTRAINT fk_rn_location FOREIGN KEY (return_location_id) REFERENCES location (id),
  CONSTRAINT fk_rn_operator FOREIGN KEY (dispose_operator_id) REFERENCES sys_user (id),
  CONSTRAINT ck_rn_notified CHECK (notified_qty > 0),
  CONSTRAINT ck_rn_returned CHECK (returned_qty >= 0 AND returned_qty <= notified_qty),
  CONSTRAINT ck_rn_disposed CHECK (disposed_qty >= 0 AND disposed_qty <= returned_qty),
  CONSTRAINT ck_rn_confirm CHECK (confirm_status IN ('PENDING','CONFIRMED','UNREACHABLE')),
  CONSTRAINT ck_rn_method
    CHECK (dispose_method IS NULL OR dispose_method IN ('DESTROY','RETURN_SUPPLIER','RELEASE')),
  -- 退回三列成对：有退回量就必须有库位与时间
  CONSTRAINT ck_rn_return_pair CHECK (
    (returned_qty = 0 AND return_location_id IS NULL AND returned_at IS NULL)
    OR (returned_qty > 0 AND return_location_id IS NOT NULL AND returned_at IS NOT NULL)
  ),
  -- 处置四列成对：有处置量就必须有方式、时间、处置人
  CONSTRAINT ck_rn_dispose_pair CHECK (
    (disposed_qty = 0 AND dispose_method IS NULL AND disposed_at IS NULL AND dispose_operator_id IS NULL)
    OR (disposed_qty > 0 AND dispose_method IS NOT NULL AND disposed_at IS NOT NULL
        AND dispose_operator_id IS NOT NULL)
  )
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '召回通知（含退回与处置）';

-- =============================================================
-- 3. 演示数据：召回批次 2（留样含量不合格），通知客户 1，退回 15 并销毁
--    起始状态：批次2/库位1 可售 120；隔离区库位4 已有上一卡退回的冻结量
-- =============================================================

-- 3.1 发起召回
INSERT INTO recall (recall_no, batch_id, reason, level, status, created_by, created_at) VALUES
('RCL20260101', 2, '留样稳定性考察含量下降，低于内控标准', 'LEVEL2', 'INITIATED', 5,
 DATE_SUB(NOW(), INTERVAL 4 DAY));

-- 3.2 召回即时生效：该批次全部库位可售转冻结（账面量不变，direction = 0）
UPDATE inventory
SET qty_available = qty_available - 120.000, qty_frozen = qty_frozen + 120.000, version = version + 1
WHERE batch_id = 2 AND location_id = 1;

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at)
SELECT 'LG20260018', 'RECALL_FREEZE', 'RCL20260101', 2, 1, 0,
       120.000, i.qty_on_hand, b.unit_cost, 5, 'RCFZ:RCL20260101:2:1',
       '召回冻结（全局禁止出库）', DATE_SUB(NOW(), INTERVAL 4 DAY)
FROM inventory i JOIN batch b ON b.id = i.batch_id
WHERE i.batch_id = 2 AND i.location_id = 1;

-- 批次置为召回状态：此后任何出库校验都会拒绝该批次
UPDATE batch SET status = 'RECALLED' WHERE id = 2;

-- 3.3 通知客户（该客户该批次累计购买 30）
UPDATE recall SET status = 'NOTIFYING' WHERE recall_no = 'RCL20260101';

INSERT INTO recall_notice
(recall_id, customer_id, notified_qty, notified_at, confirm_status, remark, created_at)
VALUES (1, 1, 30.000, DATE_SUB(NOW(), INTERVAL 4 DAY), 'CONFIRMED', '电话+书面通知', DATE_SUB(NOW(), INTERVAL 4 DAY));

-- 3.4 客户退回 15：入隔离库位冻结（只加账面量与冻结量，不加可售）
UPDATE recall SET status = 'RETURNING' WHERE recall_no = 'RCL20260101';

INSERT INTO inventory (batch_id, location_id, qty_on_hand, qty_available, qty_frozen, version)
VALUES (2, 4, 15.000, 0.000, 15.000, 1)
ON DUPLICATE KEY UPDATE qty_on_hand = qty_on_hand + 15.000,
                        qty_frozen = qty_frozen + 15.000,
                        version = version + 1;

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at)
SELECT 'LG20260019', 'RECALL_RETURN_IN', 'RCL20260101', 2, 4, 1,
       15.000, i.qty_on_hand, b.unit_cost, 3, 'RCRET:RCL20260101:2:4',
       '召回退回入库（冻结待处置）', DATE_SUB(NOW(), INTERVAL 2 DAY)
FROM inventory i JOIN batch b ON b.id = i.batch_id
WHERE i.batch_id = 2 AND i.location_id = 4;

UPDATE recall_notice
SET returned_qty = 15.000, return_location_id = 4, returned_at = DATE_SUB(NOW(), INTERVAL 2 DAY)
WHERE recall_id = 1 AND customer_id = 1;

-- 3.5 处置：销毁 15（账面量真正减少，direction = -1）
UPDATE inventory
SET qty_on_hand = qty_on_hand - 15.000, qty_frozen = qty_frozen - 15.000, version = version + 1
WHERE batch_id = 2 AND location_id = 4;

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at)
SELECT 'LG20260020', 'RECALL_DISPOSE', 'RCL20260101', 2, 4, -1,
       15.000, i.qty_on_hand, b.unit_cost, 5, 'RCDIS:RCL20260101:2:4',
       '召回处置：监督销毁', DATE_SUB(NOW(), INTERVAL 1 DAY)
FROM inventory i JOIN batch b ON b.id = i.batch_id
WHERE i.batch_id = 2 AND i.location_id = 4;

UPDATE recall_notice
SET disposed_qty = 15.000, dispose_method = 'DESTROY',
    disposed_at = DATE_SUB(NOW(), INTERVAL 1 DAY), dispose_operator_id = 5
WHERE recall_id = 1 AND customer_id = 1;

-- 3.6 关闭召回（所有通知单闭环且无未处置退回量才允许关闭，由服务层校验）
UPDATE recall SET status = 'CLOSED', closed_at = DATE_SUB(NOW(), INTERVAL 1 DAY)
WHERE recall_no = 'RCL20260101';

-- =============================================================
-- 4. 对账与反例自测
-- =============================================================
-- 对账①：每个 (批次,库位) 流水净额 = 账面量，应返回 0 行
-- SELECT v.batch_id, v.location_id, v.qty_on_hand,
--        COALESCE(SUM(l.change_qty * l.direction), 0) AS 流水净额
-- FROM inventory v LEFT JOIN stock_ledger l
--        ON l.batch_id = v.batch_id AND l.location_id = v.location_id
-- GROUP BY v.id, v.batch_id, v.location_id, v.qty_on_hand
-- HAVING v.qty_on_hand <> COALESCE(SUM(l.change_qty * l.direction), 0);

-- 对账②：召回通知的回退量不得超过该客户该批次已购量，应返回 0 行
-- SELECT n.id, n.notified_qty, n.returned_qty FROM recall_notice n
-- WHERE n.returned_qty > n.notified_qty;

-- 对账③：召回关闭时不存在"已退回未处置"的通知单，应返回 0 行
-- SELECT r.recall_no, n.customer_id, n.returned_qty, n.disposed_qty
-- FROM recall r JOIN recall_notice n ON n.recall_id = r.id
-- WHERE r.status = 'CLOSED' AND n.returned_qty > n.disposed_qty;

-- 反例① 重复召回单号，应报 1062
-- INSERT INTO recall (recall_no,batch_id,reason,created_by) VALUES ('RCL20260101',2,'x',5);

-- 反例② 非法召回级别，应报 3819
-- INSERT INTO recall (recall_no,batch_id,reason,level,created_by) VALUES ('RCL20260099',2,'x','LEVEL9',5);

-- 反例③ 已关闭却没有关闭时间，应报 3819
-- INSERT INTO recall (recall_no,batch_id,reason,status,created_by) VALUES ('RCL20260098',2,'x','CLOSED',5);

-- 反例④ 同一召回对同一客户重复通知，应报 1062
-- INSERT INTO recall_notice (recall_id,customer_id,notified_qty,notified_at) VALUES (1,1,10,NOW());

-- 反例⑤ 退回量超过通知量，应报 3819
-- INSERT INTO recall_notice (recall_id,customer_id,notified_qty,notified_at,returned_qty,return_location_id,returned_at)
-- VALUES (1,2,10,NOW(),11,4,NOW());

-- 反例⑥ 处置量超过退回量，应报 3819
-- UPDATE recall_notice SET disposed_qty = 20 WHERE id = 1;

-- 反例⑦ 有退回量但没有退回时间/库位（成对约束），应报 3819 ck_rn_return_pair
-- UPDATE recall_notice SET returned_qty = 20, returned_at = NULL WHERE id = 1;

-- 反例⑧ 非法处置方式，应报 3819
-- UPDATE recall_notice SET dispose_method = 'BURN' WHERE id = 1;

-- 反例⑨ 批次不存在，应报 1452
-- INSERT INTO recall (recall_no,batch_id,reason,created_by) VALUES ('RCL20260097',999,'x',5);

-- 反例⑩ 客户不存在，应报 1452
-- INSERT INTO recall_notice (recall_id,customer_id,notified_qty,notified_at) VALUES (1,999,1,NOW());

-- =============================================================
-- 5. 自检题参考答案
-- =============================================================
-- Q1 召回为什么先冻结、再通知、最后处置？
--    冻结是"止损"：药已经流出去，但仓里剩下的必须先锁死，否则通知期间还能
--    继续卖。通知是"找回"：按已销售记录逐客户登记应退量。处置是"了结"：
--    退回的药不能放着占库存，销毁或退供应商都要留证据。三步顺序不能颠倒，
--    因为冻结晚一步就可能多卖出一批有问题的药。
--
-- Q2 为什么通知单上要存 notified_qty？
--    它是"该客户该批次已购量"，即退回上限。存下来而不是每次去 sales_order_item
--    汇总，一是退回登记时能立刻校验 returned_qty <= notified_qty，二是冻结了
--    召回发起那一刻的可退口径——之后客户再有新销售也不影响本次召回的应退量。
--
-- Q3 一张通知单同时存退回与处置，会不会违反范式？
--    不会。通知、退回、处置是同一张单据上的三个顺序阶段，1:1 关系，合并是
--    为了"一行看完一个客户的召回闭环"，避免三张表 JOIN 才知道"谁还没处置"。
--    代价是列可空，所以用 ck_rn_return_pair / ck_rn_dispose_pair 两条 CHECK
--    保证"量、时间、人"成对出现，避免半截数据。若将来需要多次退回或多次
--    处置（分批销毁），才应拆成独立的退回/处置明细表。

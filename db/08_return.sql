USE med_trace;

DROP TABLE IF EXISTS sales_return;

-- ---------- 1. 退货单（一行一单，按原销售明细行建单） ----------
CREATE TABLE sales_return (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  return_no      VARCHAR(32)     NOT NULL COMMENT '退货单号',
  so_id          BIGINT UNSIGNED NOT NULL COMMENT '原销售单（受控冗余，便于按单查退货）',
  so_item_id     BIGINT UNSIGNED NOT NULL COMMENT '原销售明细（退货上限的依据）',
  customer_id    BIGINT UNSIGNED NOT NULL COMMENT '客户',
  batch_id       BIGINT UNSIGNED NOT NULL COMMENT '退回批次（须与原销售明细一致）',
  location_id    BIGINT UNSIGNED NOT NULL COMMENT '退回入库库位（默认原发货库位）',
  qty            DECIMAL(14,3)   NOT NULL COMMENT '退货数量（基本单位）',
  unit_price     DECIMAL(14,4)   NOT NULL COMMENT '原销售单价（快照，冲减应收用）',
  amount         DECIMAL(14,2)   NOT NULL COMMENT '退货金额',
  reason         VARCHAR(255)    NOT NULL COMMENT '退货原因',
  status         VARCHAR(20)     NOT NULL DEFAULT 'PENDING_QC'
                 COMMENT 'PENDING_QC 待检 / PASSED 合格回可售 / REJECTED 不合格隔离 / CLOSED 已结案',
  created_by     BIGINT UNSIGNED NOT NULL COMMENT '登记人',
  created_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '登记时间',
  qc_result      VARCHAR(10)     DEFAULT NULL COMMENT '质检结论 PASS/FAIL，空表示未裁决',
  qc_conclusion  VARCHAR(255)    DEFAULT NULL COMMENT '质检说明（不合格须写明原因）',
  qc_operator_id BIGINT UNSIGNED DEFAULT NULL COMMENT '质检人',
  qc_at          DATETIME        DEFAULT NULL COMMENT '质检时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_sr_no (return_no),
  KEY idx_sr_soitem (so_item_id),
  KEY idx_sr_batch (batch_id),
  KEY idx_sr_customer_status (customer_id, status, created_at),
  KEY idx_sr_location (location_id),
  KEY idx_sr_creator (created_by),
  KEY idx_sr_qc_operator (qc_operator_id),
  CONSTRAINT fk_sr_so FOREIGN KEY (so_id) REFERENCES sales_order (id),
  CONSTRAINT fk_sr_soitem FOREIGN KEY (so_item_id) REFERENCES sales_order_item (id),
  CONSTRAINT fk_sr_customer FOREIGN KEY (customer_id) REFERENCES customer (id),
  CONSTRAINT fk_sr_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_sr_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT fk_sr_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT fk_sr_qc_operator FOREIGN KEY (qc_operator_id) REFERENCES sys_user (id),
  CONSTRAINT ck_sr_status
    CHECK (status IN ('PENDING_QC','PASSED','REJECTED','CLOSED')),
  CONSTRAINT ck_sr_qty CHECK (qty > 0),
  CONSTRAINT ck_sr_price CHECK (unit_price >= 0),
  -- 金额必须等于数量 × 单价，容差 0.01 吸收两位小数舍入（DECIMAL 精确计算，不会漂移）
  CONSTRAINT ck_sr_amount CHECK (amount >= 0 AND ABS(amount - qty * unit_price) < 0.01),
  CONSTRAINT ck_sr_qc_result CHECK (qc_result IS NULL OR qc_result IN ('PASS','FAIL')),
  -- 状态与质检结论自洽：三条分支都不产生 NULL，避免 UNKNOWN 被放行
  CONSTRAINT ck_sr_qc_state CHECK (
    (status = 'PENDING_QC' AND qc_result IS NULL)
    OR (status <> 'PENDING_QC' AND qc_result IS NOT NULL
        AND qc_operator_id IS NOT NULL AND qc_at IS NOT NULL
        AND ((status = 'PASSED'   AND qc_result = 'PASS')
          OR (status = 'REJECTED' AND qc_result = 'FAIL')
          OR (status = 'CLOSED')))
  )
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '销售退货（含质检结论）';

-- =============================================================
-- 2. 演示数据：一单合格回可售，一单临期隔离
--    起始状态（T07 结束）：批次1/库位1 = 300，批次2/库位1 = 120
-- =============================================================

-- ---------- 2.1 退货单 1：批次 1 退 10，质检合格 → 回可售 ----------
INSERT INTO sales_return
(return_no, so_id, so_item_id, customer_id, batch_id, location_id, qty, unit_price, amount,
 reason, status, created_by, created_at)
VALUES
('SR20260101', 1, 1, 1, 1, 1, 10.000, 9.8000, 98.00,
 '客户药品包装挤压，未开封', 'PENDING_QC', 4, DATE_SUB(NOW(), INTERVAL 6 DAY));

-- ① 登记入库：只加账面量与冻结量，可售不动（300 → 310，冻结 0 → 10）
UPDATE inventory
SET qty_on_hand = qty_on_hand + 10, qty_frozen = qty_frozen + 10, version = version + 1
WHERE batch_id = 1 AND location_id = 1;

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, biz_item_id, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at) VALUES
('LG20260013','SALE_RETURN_IN','SR20260101',1,1,1, 1, 10.000, 310.000, 9.8000, 3,
 'SRIN:SR20260101:1:1', '退货待检入库', DATE_SUB(NOW(), INTERVAL 6 DAY));

-- ② 累计退货量：带条件更新，越界则影响 0 行（服务层据此报错）
UPDATE sales_order_item
SET returned_qty = returned_qty + 10
WHERE id = 1 AND returned_qty + 10 <= shipped_qty;

-- ③ 质检合格（剩余效期 700 天 > 90 天）：冻结 → 可售，账面量不变
UPDATE sales_return
SET status = 'PASSED', qc_result = 'PASS', qc_conclusion = '外观完好，剩余效期 700 天',
    qc_operator_id = 5, qc_at = DATE_SUB(NOW(), INTERVAL 5 DAY)
WHERE return_no = 'SR20260101' AND status = 'PENDING_QC';

UPDATE inventory
SET qty_available = qty_available + 10, qty_frozen = qty_frozen - 10, version = version + 1
WHERE batch_id = 1 AND location_id = 1;

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, biz_item_id, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at) VALUES
('LG20260014','RETURN_RELEASE','SR20260101',1,1,1, 0, 10.000, 310.000, 8.5000, 5,
 'SRREL:SR20260101:1:1', '退货质检放行', DATE_SUB(NOW(), INTERVAL 5 DAY));

UPDATE sales_return SET status = 'CLOSED' WHERE return_no = 'SR20260101';

-- ---------- 2.2 退货单 2：批次 2 退 5，临期不合格 → 转隔离库位 ----------
INSERT INTO sales_return
(return_no, so_id, so_item_id, customer_id, batch_id, location_id, qty, unit_price, amount,
 reason, status, created_by, created_at)
VALUES
('SR20260102', 1, 2, 1, 2, 1, 5.000, 9.8000, 49.00,
 '客户库存积压退回', 'PENDING_QC', 4, DATE_SUB(NOW(), INTERVAL 3 DAY));

-- ① 登记入库：批次2/库位1 账面 120 → 125，冻结 0 → 5
UPDATE inventory
SET qty_on_hand = qty_on_hand + 5, qty_frozen = qty_frozen + 5, version = version + 1
WHERE batch_id = 2 AND location_id = 1;

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, biz_item_id, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at) VALUES
('LG20260015','SALE_RETURN_IN','SR20260102',2,2,1, 1, 5.000, 125.000, 9.8000, 3,
 'SRIN:SR20260102:2:1', '退货待检入库', DATE_SUB(NOW(), INTERVAL 3 DAY));

UPDATE sales_order_item
SET returned_qty = returned_qty + 5
WHERE id = 2 AND returned_qty + 5 <= shipped_qty;

-- ② 质检不合格（剩余效期 25 天 < 90 天，不得回可售）
UPDATE sales_return
SET status = 'REJECTED', qc_result = 'FAIL',
    qc_conclusion = '剩余效期 25 天，不足 90 天，不予回可售',
    qc_operator_id = 5, qc_at = DATE_SUB(NOW(), INTERVAL 2 DAY)
WHERE return_no = 'SR20260102' AND status = 'PENDING_QC';

-- ③ 整批状态不动（批次 2 仍 NORMAL），只把退回的这 5 个从主仓搬到隔离库位 4
UPDATE inventory
SET qty_on_hand = qty_on_hand - 5, qty_frozen = qty_frozen - 5, version = version + 1
WHERE batch_id = 2 AND location_id = 1;

INSERT INTO inventory (batch_id, location_id, qty_on_hand, qty_available, qty_frozen, version)
VALUES (2, 4, 5.000, 0.000, 5.000, 1);

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, biz_item_id, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at) VALUES
('LG20260016','RETURN_ISOLATE','SR20260102',2,2,1, -1, 5.000, 120.000, 8.8000, 5,
 'SRISO:SR20260102:2:1', '不合格退回出库位', DATE_SUB(NOW(), INTERVAL 2 DAY)),
('LG20260017','RETURN_ISOLATE','SR20260102',2,2,4, 1, 5.000,   5.000, 8.8000, 5,
 'SRISO:SR20260102:2:4', '不合格退回入隔离区', DATE_SUB(NOW(), INTERVAL 2 DAY));

UPDATE sales_return SET status = 'CLOSED' WHERE return_no = 'SR20260102';

USE med_trace;

DROP TABLE IF EXISTS receipt;
DROP TABLE IF EXISTS receivable;

-- =============================================================
-- 1. 应收（出库确认即生成；退货裁决后按原单价冲减）
--    (source_type, source_id) 唯一：同一张出库单只能生成一条应收，天然防重复
-- =============================================================
CREATE TABLE receivable (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  receivable_no   VARCHAR(32)     NOT NULL COMMENT '应收单号',
  customer_id     BIGINT UNSIGNED NOT NULL COMMENT '客户',
  source_type     VARCHAR(20)     NOT NULL DEFAULT 'DELIVERY'
                  COMMENT 'DELIVERY 出库应收 / MANUAL 手工调整',
  source_id       BIGINT UNSIGNED NOT NULL COMMENT '来源单据 ID（多态引用，不建外键）',
  amount          DECIMAL(14,2)   NOT NULL COMMENT '应收金额（已被退货冲减后的净额）',
  received_amount DECIMAL(14,2)   NOT NULL DEFAULT 0.00 COMMENT '已收金额',
  status          VARCHAR(20)     NOT NULL DEFAULT 'UNPAID'
                  COMMENT 'UNPAID 未收 / PARTIAL 部分收 / SETTLED 已结清 / CANCELLED 已作废',
  due_date        DATE            DEFAULT NULL COMMENT '到期日（账期客户 = 出库日 + 账期）',
  remark          VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                                  ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_ar_no (receivable_no),
  UNIQUE KEY uk_ar_source (source_type, source_id),
  KEY idx_ar_customer (customer_id, status, created_at),
  KEY idx_ar_due (due_date),
  CONSTRAINT fk_ar_customer FOREIGN KEY (customer_id) REFERENCES customer (id),
  CONSTRAINT ck_ar_source CHECK (source_type IN ('DELIVERY','MANUAL')),
  CONSTRAINT ck_ar_amount CHECK (amount >= 0),
  -- 已收不得超过应收：退货冲减若导致"应收 < 已收"，数据库直接拒绝，需走退款流程
  CONSTRAINT ck_ar_received CHECK (received_amount >= 0 AND received_amount <= amount),
  CONSTRAINT ck_ar_status CHECK (status IN ('UNPAID','PARTIAL','SETTLED','CANCELLED')),
  -- 状态必须与已收金额自洽，避免"已结清但一分未收"
  CONSTRAINT ck_ar_state CHECK (
    (status = 'UNPAID'  AND received_amount = 0)
    OR (status = 'PARTIAL' AND received_amount > 0 AND received_amount < amount)
    OR (status = 'SETTLED' AND amount > 0 AND received_amount = amount)
    OR (status = 'CANCELLED' AND received_amount = 0)
  )
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '应收账款';

-- =============================================================
-- 2. 收款（一张应收可分次收款，明细只追加不修改）
-- =============================================================
CREATE TABLE receipt (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  receipt_no    VARCHAR(32)     NOT NULL COMMENT '收款单号',
  receivable_id BIGINT UNSIGNED NOT NULL COMMENT '对应应收单',
  amount        DECIMAL(14,2)   NOT NULL COMMENT '本次收款金额',
  method        VARCHAR(20)     NOT NULL DEFAULT 'TRANSFER'
                COMMENT 'CASH 现金 / TRANSFER 转账 / CHECK 支票 / OTHER 其他',
  received_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '到账时间',
  operator_id   BIGINT UNSIGNED NOT NULL COMMENT '经办人',
  remark        VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                                ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_receipt_no (receipt_no),
  KEY idx_receipt_ar (receivable_id),
  KEY idx_receipt_time (received_at),
  KEY idx_receipt_operator (operator_id),
  CONSTRAINT fk_receipt_ar FOREIGN KEY (receivable_id) REFERENCES receivable (id),
  CONSTRAINT fk_receipt_operator FOREIGN KEY (operator_id) REFERENCES sys_user (id),
  CONSTRAINT ck_receipt_amount CHECK (amount > 0),
  CONSTRAINT ck_receipt_method CHECK (method IN ('CASH','TRANSFER','CHECK','OTHER'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '收款单';

-- =============================================================
-- 3. 演示数据：出库 784 → 两次退货冲减 147 → 收款 336（部分收）
-- =============================================================

-- 3.1 出库确认即生成应收（对应 T07 的 DL20260101，客户 1，账期 30 天）
INSERT INTO receivable
(receivable_no, customer_id, source_type, source_id, amount, received_amount, status, due_date, remark, created_at)
VALUES
('AR20260101', 1, 'DELIVERY', 1, 784.00, 0.00, 'UNPAID',
 DATE_ADD(CURDATE(), INTERVAL 20 DAY), 'SO20260101 出库应收', DATE_SUB(NOW(), INTERVAL 10 DAY));

-- 3.2 退货冲减（服务层在退货裁决后调用，金额取自 sales_return.amount）
--     冲减 = 98.00（SR20260101 合格）+ 49.00（SR20260102 隔离），784 - 147 = 637
UPDATE receivable SET amount = amount - 98.00 WHERE receivable_no = 'AR20260101';
UPDATE receivable SET amount = amount - 49.00 WHERE receivable_no = 'AR20260101';

-- 3.3 客户转账 336：部分收款，状态由 UNPAID 变 PARTIAL
INSERT INTO receipt (receipt_no, receivable_id, amount, method, received_at, operator_id, remark) VALUES
('RC20260101', 1, 336.00, 'TRANSFER', DATE_SUB(NOW(), INTERVAL 2 DAY), 1, '首笔货款');

UPDATE receivable
SET received_amount = 336.00, status = 'PARTIAL'
WHERE receivable_no = 'AR20260101';

-- =============================================================
-- 4. 对账与反例自测
-- =============================================================
-- 对账①：应收已收 = 收款单合计，应返回 0 行
-- SELECT r.id, r.receivable_no, r.received_amount, COALESCE(SUM(c.amount),0) AS 收款合计
-- FROM receivable r LEFT JOIN receipt c ON c.receivable_id = r.id
-- GROUP BY r.id, r.receivable_no, r.received_amount
-- HAVING r.received_amount <> COALESCE(SUM(c.amount),0);

-- 对账②：应收金额 = 销售金额 - 退货金额（需已建 T08 退货表），应得 637 = 784 - 147
-- SELECT r.receivable_no, r.amount,
--        (SELECT SUM(i.qty * i.unit_price) FROM sales_order_item i WHERE i.so_id = 1) AS 销售金额,
--        (SELECT COALESCE(SUM(s.amount),0) FROM sales_return s WHERE s.so_id = 1)     AS 退货金额
-- FROM receivable r WHERE r.receivable_no = 'AR20260101';

-- 反例① 重复应收单号，应报 1062
-- INSERT INTO receivable (receivable_no,customer_id,source_type,source_id,amount)
-- VALUES ('AR20260101',1,'DELIVERY',1,100.00);

-- 反例② 同一张出库单重复生成应收，应报 1062
-- INSERT INTO receivable (receivable_no,customer_id,source_type,source_id,amount)
-- VALUES ('AR20269999',1,'DELIVERY',1,100.00);

-- 反例③ 已收大于应收，应报 3819
-- UPDATE receivable SET received_amount = 999.00 WHERE id = 1;

-- 反例④ 状态与金额矛盾（标成部分收却一分未收），应报 3819
-- UPDATE receivable SET status = 'PARTIAL', received_amount = 0.00 WHERE id = 1;

-- 反例⑤ 非法状态，应报 3819
-- UPDATE receivable SET status = 'PAID' WHERE id = 1;

-- 反例⑥ 收款金额为 0，应报 3819
-- INSERT INTO receipt (receipt_no,receivable_id,amount,method,operator_id) VALUES ('RC20269999',1,0,'CASH',1);

-- 反例⑦ 非法收款方式，应报 3819
-- INSERT INTO receipt (receipt_no,receivable_id,amount,method,operator_id) VALUES ('RC20269998',1,1.00,'WECHAT',1);

-- 反例⑧ 收款指向不存在的应收，应报 1452
-- INSERT INTO receipt (receipt_no,receivable_id,amount,method,operator_id) VALUES ('RC20269997',999,1.00,'CASH',1);

-- 反例⑨ 客户不存在，应报 1452
-- INSERT INTO receivable (receivable_no,customer_id,source_type,source_id,amount)
-- VALUES ('AR20269996',999,'DELIVERY',9,100.00);

-- 反例⑩ 已收款后再冲减导致应收 < 已收，应报 3819（提示：必须先退款或走调整单）
-- UPDATE receivable SET amount = 100.00 WHERE id = 1;

-- =============================================================
-- 5. 自检题参考答案
-- =============================================================
-- Q1 为什么 (source_type, source_id) 要建唯一键？
--    应收由业务动作自动生成，出库接口被重复提交（双击、重试）就会重复生成
--    应收，客户会被重复催款。唯一键把"一张出库单只能有一条应收"变成数据库
--    事实，服务层捕获 1062 后返回首次结果即可，这就是幂等。
--
-- Q2 退货为什么要冲减应收，而不是新增一条负数应收？
--    本方案只保留"一张出库一张应收"，冲减直接改 amount 并保留冲减凭证在
--    sales_return（可重新加总校验）。若新增负数行，则应收表里正负混排，
--    账龄分析、对账单、状态机都要额外区分，收益不抵复杂度。代价是金额被
--    覆盖，所以报告里要说明：历史金额可随时用"出库明细 - 退货明细"重算。
--
-- Q3 已收款之后再退货，为什么数据库会报错？
--    ck_ar_received 规定 received_amount <= amount。客户已付清后再退货，
--    冲减会让应收小于已收，说明"公司欠客户钱"，这不是应收能表达的状态，
--    必须走退款单或抵扣下笔订单。数据库拦下来，是为了逼迫业务显式处理，
--    而不是悄悄把应收改成负数。

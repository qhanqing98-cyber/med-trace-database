USE med_trace;

DROP TABLE IF EXISTS batch;

CREATE TABLE batch (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  drug_id          BIGINT UNSIGNED NOT NULL COMMENT '所属药品',
  batch_no         VARCHAR(64)     NOT NULL COMMENT '生产批号',
  production_date  DATE            NOT NULL COMMENT '生产日期',
  expiry_date      DATE            NOT NULL COMMENT '有效期至（含当日可售）',
  supplier_id      BIGINT UNSIGNED NOT NULL COMMENT '来源供应商',
  unit_cost        DECIMAL(14,4)   NOT NULL DEFAULT 0.0000 COMMENT '基本单位成本（基本单位进价）',
  status           VARCHAR(20)     NOT NULL DEFAULT 'NORMAL'
                   COMMENT 'NORMAL 正常 / QUARANTINE 待检隔离 / EXPIRED 过期 / RECALLED 召回 / DISPOSED 已处置',
  first_inbound_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '首次入库时间',
  created_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_batch_drug_no (drug_id, batch_no),
  KEY idx_batch_expiry (expiry_date, status),
  KEY idx_batch_supplier (supplier_id),
  CONSTRAINT fk_batch_drug FOREIGN KEY (drug_id) REFERENCES drug (id),
  CONSTRAINT fk_batch_supplier FOREIGN KEY (supplier_id) REFERENCES supplier (id),
  CONSTRAINT ck_batch_status
    CHECK (status IN ('NORMAL','QUARANTINE','EXPIRED','RECALLED','DISPOSED')),
  CONSTRAINT ck_batch_date CHECK (expiry_date > production_date),
  CONSTRAINT ck_batch_cost CHECK (unit_cost >= 0)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '药品批次';

-- ---------- 演示批次：日期相对当天生成，长期可用 ----------
INSERT INTO batch (drug_id, batch_no, production_date, expiry_date, supplier_id, unit_cost, status, first_inbound_at) VALUES
(1, 'AMX20250101', DATE_SUB(CURDATE(), INTERVAL 120 DAY), DATE_ADD(CURDATE(), INTERVAL 700 DAY), 1, 8.5000, 'NORMAL',  DATE_SUB(NOW(), INTERVAL 120 DAY)),
(1, 'AMX20250615', DATE_SUB(CURDATE(), INTERVAL 60 DAY),  DATE_ADD(CURDATE(), INTERVAL 25 DAY),  1, 8.8000, 'NORMAL',  DATE_SUB(NOW(), INTERVAL 60 DAY)),
(2, 'BLF20240301', DATE_SUB(CURDATE(), INTERVAL 500 DAY), DATE_SUB(CURDATE(), INTERVAL 20 DAY),  1, 6.2000, 'EXPIRED', DATE_SUB(NOW(), INTERVAL 500 DAY)),
(3, 'NS20250707',  DATE_SUB(CURDATE(), INTERVAL 80 DAY),  DATE_ADD(CURDATE(), INTERVAL 365 DAY), 3, 3.2000, 'NORMAL',  DATE_SUB(NOW(), INTERVAL 80 DAY));

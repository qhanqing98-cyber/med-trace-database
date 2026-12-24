USE med_trace;

DROP TABLE IF EXISTS inbound_item;
DROP TABLE IF EXISTS inbound;
DROP TABLE IF EXISTS arrival;


CREATE TABLE arrival (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  arrival_no VARCHAR(32)     NOT NULL COMMENT '到货单号',
  po_id      BIGINT UNSIGNED NOT NULL COMMENT '关联采购单',
  arrived_at DATETIME        NOT NULL COMMENT '到货时间',
  status     VARCHAR(20)     NOT NULL DEFAULT 'PENDING' COMMENT 'PENDING/INSPECTED/CANCELLED',
  created_by BIGINT UNSIGNED NOT NULL COMMENT '登记人',
  remark     VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  PRIMARY KEY (id),
  UNIQUE KEY uk_arrival_no (arrival_no),
  KEY idx_arrival_po (po_id, status),
  KEY idx_arrival_creator (created_by),
  CONSTRAINT fk_arrival_po FOREIGN KEY (po_id) REFERENCES purchase_order (id),
  CONSTRAINT fk_arrival_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT ck_arrival_status CHECK (status IN ('PENDING','INSPECTED','CANCELLED'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '到货登记';


CREATE TABLE inbound (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  inbound_no   VARCHAR(32)     NOT NULL COMMENT '入库单号',
  arrival_id   BIGINT UNSIGNED NOT NULL COMMENT '关联到货单',
  warehouse_id BIGINT UNSIGNED NOT NULL COMMENT '入库仓库',
  status       VARCHAR(20)     NOT NULL DEFAULT 'DRAFT' COMMENT 'DRAFT/CONFIRMED/CANCELLED',
  created_by   BIGINT UNSIGNED NOT NULL COMMENT '制单人',
  confirmed_by BIGINT UNSIGNED DEFAULT NULL COMMENT '确认人',
  confirmed_at DATETIME        DEFAULT NULL COMMENT '确认时间',
  remark       VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  PRIMARY KEY (id),
  UNIQUE KEY uk_inbound_no (inbound_no),
  KEY idx_inbound_arrival (arrival_id),
  KEY idx_inbound_wh (warehouse_id),
  KEY idx_inbound_creator (created_by),
  KEY idx_inbound_confirmer (confirmed_by),
  CONSTRAINT fk_inbound_arrival FOREIGN KEY (arrival_id) REFERENCES arrival (id),
  CONSTRAINT fk_inbound_wh FOREIGN KEY (warehouse_id) REFERENCES warehouse (id),
  CONSTRAINT fk_inbound_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT fk_inbound_confirmer FOREIGN KEY (confirmed_by) REFERENCES sys_user (id),
  CONSTRAINT ck_inbound_status CHECK (status IN ('DRAFT','CONFIRMED','CANCELLED'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '验收入库单头';

CREATE TABLE inbound_item (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  inbound_id  BIGINT UNSIGNED NOT NULL COMMENT '所属入库单',
  po_item_id  BIGINT UNSIGNED NOT NULL COMMENT '关联采购明细',
  batch_id    BIGINT UNSIGNED NOT NULL COMMENT '入哪一批',
  location_id BIGINT UNSIGNED NOT NULL COMMENT '入哪个库位',
  qty         DECIMAL(14,3)   NOT NULL COMMENT '入库数量（基本单位）',
  unit_cost   DECIMAL(14,4)   NOT NULL COMMENT '基本单位成本',
  qc_result   VARCHAR(10)     NOT NULL DEFAULT 'PASS' COMMENT 'PASS 合格入可售 / FAIL 隔离',
  remark      VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  PRIMARY KEY (id),
  KEY idx_ii_inbound (inbound_id),
  KEY idx_ii_poitem (po_item_id),
  KEY idx_ii_batch (batch_id),
  KEY idx_ii_location (location_id),
  CONSTRAINT fk_ii_inbound FOREIGN KEY (inbound_id) REFERENCES inbound (id) ON DELETE CASCADE,
  CONSTRAINT fk_ii_poitem FOREIGN KEY (po_item_id) REFERENCES purchase_order_item (id),
  CONSTRAINT fk_ii_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_ii_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT ck_ii_qty CHECK (qty > 0),
  CONSTRAINT ck_ii_cost CHECK (unit_cost >= 0),
  CONSTRAINT ck_ii_qc CHECK (qc_result IN ('PASS','FAIL'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '验收入库明细';

INSERT INTO arrival (arrival_no, po_id, arrived_at, status, created_by, remark) VALUES
('AR20260101', 1, DATE_SUB(NOW(), INTERVAL 118 DAY), 'INSPECTED', 2, '整单一次到货，分两个批次'),
('AR20260102', 2, DATE_SUB(NOW(), INTERVAL 5 DAY),   'PENDING',   2, '待仓库验收');

INSERT INTO inbound (inbound_no, arrival_id, warehouse_id, status, created_by, confirmed_by, confirmed_at, remark) VALUES
('IN20260101', 1, 1, 'CONFIRMED', 3, 3, DATE_SUB(NOW(), INTERVAL 118 DAY), '全部合格');

INSERT INTO inbound_item (inbound_id, po_item_id, batch_id, location_id, qty, unit_cost, qc_result) VALUES
(1, 1, 1, 1, 350.000, 8.5000, 'PASS'),
(1, 2, 2, 1, 150.000, 8.8000, 'PASS');
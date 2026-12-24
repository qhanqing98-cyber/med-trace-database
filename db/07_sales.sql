USE med_trace;

DROP TABLE IF EXISTS delivery_item;
DROP TABLE IF EXISTS delivery;
DROP TABLE IF EXISTS sales_order_item;
DROP TABLE IF EXISTS sales_order;

CREATE TABLE sales_order (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  order_no     VARCHAR(32)     NOT NULL COMMENT '销售单号',
  customer_id  BIGINT UNSIGNED NOT NULL COMMENT '客户',
  status       VARCHAR(20)     NOT NULL DEFAULT 'NEW'
               COMMENT 'NEW/ALLOCATED/PARTIAL/SHIPPED/CLOSED/CANCELLED',
  total_amount DECIMAL(14,2)   NOT NULL DEFAULT 0.00 COMMENT '总金额',
  remark       VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  created_by   BIGINT UNSIGNED NOT NULL COMMENT '制单人',
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                               ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_so_no (order_no),
  KEY idx_so_customer (customer_id, status, created_at),
  KEY idx_so_creator (created_by),
  CONSTRAINT fk_so_customer FOREIGN KEY (customer_id) REFERENCES customer (id),
  CONSTRAINT fk_so_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT ck_so_status
    CHECK (status IN ('NEW','ALLOCATED','PARTIAL','SHIPPED','CLOSED','CANCELLED')),
  CONSTRAINT ck_so_amount CHECK (total_amount >= 0)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '销售订单头';

CREATE TABLE sales_order_item (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  so_id        BIGINT UNSIGNED NOT NULL COMMENT '所属销售单',
  drug_id      BIGINT UNSIGNED NOT NULL COMMENT '药品',
  batch_id     BIGINT UNSIGNED NOT NULL COMMENT '指定批次（追溯最小单元）',
  location_id  BIGINT UNSIGNED DEFAULT NULL COMMENT '发货库位',
  drug_name    VARCHAR(128)    NOT NULL COMMENT '药品名快照',
  drug_spec    VARCHAR(64)     NOT NULL COMMENT '规格快照',
  base_unit    VARCHAR(16)     NOT NULL COMMENT '基本单位快照',
  qty          DECIMAL(14,3)   NOT NULL COMMENT '销售数量（基本单位）',
  unit_price   DECIMAL(14,4)   NOT NULL COMMENT '销售单价（快照）',
  amount       DECIMAL(14,2)   NOT NULL COMMENT '金额',
  shipped_qty  DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '累计发货量',
  returned_qty DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '累计退货量',
  PRIMARY KEY (id),
  KEY idx_soi_so (so_id),
  KEY idx_soi_drug (drug_id),
  KEY idx_soi_batch (batch_id),
  KEY idx_soi_location (location_id),
  CONSTRAINT fk_soi_so FOREIGN KEY (so_id) REFERENCES sales_order (id) ON DELETE CASCADE,
  CONSTRAINT fk_soi_drug FOREIGN KEY (drug_id) REFERENCES drug (id),
  CONSTRAINT fk_soi_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_soi_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT ck_soi_qty CHECK (qty > 0),
  CONSTRAINT ck_soi_amount CHECK (amount >= 0),
  CONSTRAINT ck_soi_shipped CHECK (shipped_qty >= 0 AND shipped_qty <= qty),
  CONSTRAINT ck_soi_returned CHECK (returned_qty >= 0 AND returned_qty <= shipped_qty)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '销售订单明细（批次级）';

CREATE TABLE delivery (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  delivery_no VARCHAR(32)     NOT NULL COMMENT '出库单号',
  so_id       BIGINT UNSIGNED NOT NULL COMMENT '所属销售单',
  status      VARCHAR(20)     NOT NULL DEFAULT 'DRAFT' COMMENT 'DRAFT/CONFIRMED/CANCELLED',
  operator_id BIGINT UNSIGNED NOT NULL COMMENT '仓库操作人',
  shipped_at  DATETIME        DEFAULT NULL COMMENT '发货时间',
  remark      VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  PRIMARY KEY (id),
  UNIQUE KEY uk_delivery_no (delivery_no),
  KEY idx_delivery_so (so_id),
  KEY idx_delivery_operator (operator_id),
  CONSTRAINT fk_delivery_so FOREIGN KEY (so_id) REFERENCES sales_order (id),
  CONSTRAINT fk_delivery_operator FOREIGN KEY (operator_id) REFERENCES sys_user (id),
  CONSTRAINT ck_delivery_status CHECK (status IN ('DRAFT','CONFIRMED','CANCELLED'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '出库单头';


CREATE TABLE delivery_item (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  delivery_id BIGINT UNSIGNED NOT NULL COMMENT '所属出库单',
  so_item_id  BIGINT UNSIGNED NOT NULL COMMENT '对应销售明细',
  batch_id    BIGINT UNSIGNED NOT NULL COMMENT '实际拣货批次',
  location_id BIGINT UNSIGNED NOT NULL COMMENT '实际拣货库位',
  qty         DECIMAL(14,3)   NOT NULL COMMENT '出库数量（基本单位）',
  unit_cost   DECIMAL(14,4)   NOT NULL DEFAULT 0.0000 COMMENT '出库成本快照',
  PRIMARY KEY (id),
  KEY idx_di_delivery (delivery_id),
  KEY idx_di_soitem (so_item_id),
  KEY idx_di_batch (batch_id),
  KEY idx_di_location (location_id),
  CONSTRAINT fk_di_delivery FOREIGN KEY (delivery_id) REFERENCES delivery (id) ON DELETE CASCADE,
  CONSTRAINT fk_di_soitem FOREIGN KEY (so_item_id) REFERENCES sales_order_item (id),
  CONSTRAINT fk_di_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_di_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT ck_di_qty CHECK (qty > 0)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '出库明细';

INSERT INTO sales_order (order_no, customer_id, status, total_amount, remark, created_by) VALUES
('SO20260101', 1, 'SHIPPED', 784.00, '常规补货，两批次发货', 4);

INSERT INTO sales_order_item
(so_id, drug_id, batch_id, location_id, drug_name, drug_spec, base_unit, qty, unit_price, amount, shipped_qty, returned_qty) VALUES
(1, 1, 1, 1, '阿莫西林胶囊', '0.25g*24粒/盒', '盒', 50.000, 9.8000, 490.00, 50.000, 0.000),
(1, 1, 2, 1, '阿莫西林胶囊', '0.25g*24粒/盒', '盒', 30.000, 9.8000, 294.00, 30.000, 0.000);

INSERT INTO delivery (delivery_no, so_id, status, operator_id, shipped_at, remark) VALUES
('DL20260101', 1, 'CONFIRMED', 3, DATE_SUB(NOW(), INTERVAL 10 DAY), '按 FEFO 拣货');

INSERT INTO delivery_item (delivery_id, so_item_id, batch_id, location_id, qty, unit_cost) VALUES
(1, 1, 1, 1, 50.000, 8.5000),
(1, 2, 2, 1, 30.000, 8.8000);

-- 扣减可售与账面（真实系统由服务层在行锁内完成，这里体现结果）
UPDATE inventory SET qty_available = qty_available - 50, qty_on_hand = qty_on_hand - 50, version = version + 1
WHERE batch_id = 1 AND location_id = 1;
UPDATE inventory SET qty_available = qty_available - 30, qty_on_hand = qty_on_hand - 30, version = version + 1
WHERE batch_id = 2 AND location_id = 1;

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, biz_item_id, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at) VALUES
('LG20260011','SALE_OUT','DL20260101',1,1,1,-1, 50.000, 300.000, 8.5000, 3, 'OUT:DL20260101:1', '销售出库', DATE_SUB(NOW(), INTERVAL 10 DAY)),
('LG20260012','SALE_OUT','DL20260101',2,2,1,-1, 30.000, 120.000, 8.8000, 3, 'OUT:DL20260101:2', '销售出库', DATE_SUB(NOW(), INTERVAL 10 DAY));
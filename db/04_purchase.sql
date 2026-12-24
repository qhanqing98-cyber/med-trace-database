USE med_trace;

DROP TABLE IF EXISTS purchase_order_item;
DROP TABLE IF EXISTS purchase_order;

CREATE TABLE purchase_order (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  order_no     VARCHAR(32)     NOT NULL COMMENT '采购单号',
  supplier_id  BIGINT UNSIGNED NOT NULL COMMENT '供应商',
  status       VARCHAR(20)     NOT NULL DEFAULT 'DRAFT'
               COMMENT 'DRAFT/SUBMITTED/PARTIAL/RECEIVED/CLOSED/CANCELLED',
  total_amount DECIMAL(14,2)   NOT NULL DEFAULT 0.00 COMMENT '总金额（明细合计）',
  remark       VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  created_by   BIGINT UNSIGNED NOT NULL COMMENT '制单人',
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                               ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_po_no (order_no),
  KEY idx_po_supplier (supplier_id, status, created_at),
  KEY idx_po_creator (created_by),
  CONSTRAINT fk_po_supplier FOREIGN KEY (supplier_id) REFERENCES supplier (id),
  CONSTRAINT fk_po_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT ck_po_status
    CHECK (status IN ('DRAFT','SUBMITTED','PARTIAL','RECEIVED','CLOSED','CANCELLED')),
  CONSTRAINT ck_po_amount CHECK (total_amount >= 0)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '采购订单头';

CREATE TABLE purchase_order_item (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  po_id       BIGINT UNSIGNED NOT NULL COMMENT '所属采购单',
  drug_id     BIGINT UNSIGNED NOT NULL COMMENT '药品',
  drug_name   VARCHAR(128)    NOT NULL COMMENT '药品名快照',
  drug_spec   VARCHAR(64)     NOT NULL COMMENT '规格快照',
  base_unit   VARCHAR(16)     NOT NULL COMMENT '基本单位快照',
  pack_unit   VARCHAR(16)     DEFAULT NULL COMMENT '录入用包装单位',
  factor      DECIMAL(14,3)   NOT NULL DEFAULT 1.000 COMMENT '1 包装单位 = factor 基本单位',
  qty         DECIMAL(14,3)   NOT NULL COMMENT '采购数量（基本单位）',
  unit_price  DECIMAL(14,4)   NOT NULL COMMENT '包装单位单价（快照）',
  unit_cost   DECIMAL(14,4)   NOT NULL COMMENT '基本单位成本 = unit_price / factor',
  amount      DECIMAL(14,2)   NOT NULL COMMENT '金额 = qty * unit_cost',
  arrived_qty DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '累计到货量（基本单位）',
  remark      VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  PRIMARY KEY (id),
  KEY idx_poi_po (po_id),
  KEY idx_poi_drug (drug_id),
  CONSTRAINT fk_poi_po FOREIGN KEY (po_id) REFERENCES purchase_order (id) ON DELETE CASCADE,
  CONSTRAINT fk_poi_drug FOREIGN KEY (drug_id) REFERENCES drug (id),
  CONSTRAINT ck_poi_qty CHECK (qty > 0),
  CONSTRAINT ck_poi_amount CHECK (amount >= 0),
  CONSTRAINT ck_poi_factor CHECK (factor > 0),
  CONSTRAINT ck_poi_arrived CHECK (arrived_qty >= 0 AND arrived_qty <= qty)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '采购订单明细';

INSERT INTO purchase_order (order_no, supplier_id, status, total_amount, remark, created_by) VALUES
('PO20260101', 1, 'RECEIVED',  4295.00, '阿莫西林两个批次', 2),
('PO20260102', 3, 'SUBMITTED', 1280.00, '氯化钠补货',       2);

INSERT INTO purchase_order_item
(po_id, drug_id, drug_name, drug_spec, base_unit, pack_unit, factor, qty, unit_price, unit_cost, amount, arrived_qty) VALUES
(1, 1, '阿莫西林胶囊', '0.25g*24粒/盒', '盒', '盒', 1, 350.000, 8.5000, 8.5000, 2975.00, 350.000),
(1, 1, '阿莫西林胶囊', '0.25g*24粒/盒', '盒', '盒', 1, 150.000, 8.8000, 8.8000, 1320.00, 150.000),
(2, 3, '氯化钠注射液', '250ml/瓶',     '瓶', '瓶', 1, 400.000, 3.2000, 3.2000, 1280.00,   0.000);
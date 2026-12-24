-- =============================================================
-- 药品批次购销与质量追溯管理系统  数据库实施脚本
-- MySQL 8.4 / InnoDB / utf8mb4
-- 执行方式：mysql -u<user> -p < db/schema.sql
-- 说明：幂等可重复执行（先删视图/存储过程/表，再重建）
-- =============================================================

CREATE DATABASE IF NOT EXISTS med_trace
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE med_trace;

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

DROP VIEW IF EXISTS v_batch_flow;
DROP VIEW IF EXISTS v_receivable_status;
DROP VIEW IF EXISTS v_expiring_batch;
DROP VIEW IF EXISTS v_drug_stock;
DROP VIEW IF EXISTS v_batch_stock;
DROP PROCEDURE IF EXISTS sp_expire_batches;

DROP TABLE IF EXISTS audit_log;
DROP TABLE IF EXISTS price_change_log;
DROP TABLE IF EXISTS receipt;
DROP TABLE IF EXISTS receivable;
DROP TABLE IF EXISTS recall_disposal;
DROP TABLE IF EXISTS recall_return;
DROP TABLE IF EXISTS recall_notice;
DROP TABLE IF EXISTS recall;
DROP TABLE IF EXISTS return_inspection;
DROP TABLE IF EXISTS sales_return;
DROP TABLE IF EXISTS delivery_item;
DROP TABLE IF EXISTS delivery;
DROP TABLE IF EXISTS sales_order_item;
DROP TABLE IF EXISTS sales_order;
DROP TABLE IF EXISTS stock_adjust;
DROP TABLE IF EXISTS stock_ledger;
DROP TABLE IF EXISTS inventory;
DROP TABLE IF EXISTS inbound_item;
DROP TABLE IF EXISTS inbound;
DROP TABLE IF EXISTS arrival;
DROP TABLE IF EXISTS purchase_order_item;
DROP TABLE IF EXISTS purchase_order;
DROP TABLE IF EXISTS batch;
DROP TABLE IF EXISTS location;
DROP TABLE IF EXISTS warehouse;
DROP TABLE IF EXISTS drug_pack;
DROP TABLE IF EXISTS drug;
DROP TABLE IF EXISTS customer;
DROP TABLE IF EXISTS supplier;
DROP TABLE IF EXISTS sys_config;
DROP TABLE IF EXISTS sys_user;

SET FOREIGN_KEY_CHECKS = 1;

-- -------------------------------------------------------------
-- 1. 主数据域
-- -------------------------------------------------------------

CREATE TABLE sys_user (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  username      VARCHAR(50)     NOT NULL,
  password_hash VARCHAR(100)    NOT NULL,
  real_name     VARCHAR(50)     NOT NULL,
  role_code     VARCHAR(20)     NOT NULL COMMENT 'PURCHASER/WAREHOUSE/SALES/QA/ADMIN',
  status        TINYINT         NOT NULL DEFAULT 1 COMMENT '1 启用 0 停用',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_user_username (username),
  CONSTRAINT ck_user_role CHECK (role_code IN ('PURCHASER','WAREHOUSE','SALES','QA','ADMIN'))
) ENGINE = InnoDB COMMENT = '系统用户';

CREATE TABLE sys_config (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  config_key   VARCHAR(64)     NOT NULL,
  config_value VARCHAR(255)    NOT NULL,
  remark       VARCHAR(255)    DEFAULT NULL,
  updated_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_config_key (config_key)
) ENGINE = InnoDB COMMENT = '业务配置';

CREATE TABLE supplier (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code       VARCHAR(32)     NOT NULL,
  name       VARCHAR(128)    NOT NULL,
  contact    VARCHAR(50)     DEFAULT NULL,
  phone      VARCHAR(32)     DEFAULT NULL,
  address    VARCHAR(255)    DEFAULT NULL,
  status     TINYINT         NOT NULL DEFAULT 1,
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_supplier_code (code),
  KEY idx_supplier_name (name)
) ENGINE = InnoDB COMMENT = '供应商';

CREATE TABLE customer (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code        VARCHAR(32)     NOT NULL,
  name        VARCHAR(128)    NOT NULL,
  contact     VARCHAR(50)     DEFAULT NULL,
  phone       VARCHAR(32)     DEFAULT NULL,
  address     VARCHAR(255)    DEFAULT NULL,
  settle_type VARCHAR(20)     NOT NULL DEFAULT 'CREDIT' COMMENT 'CASH 现结 / CREDIT 账期',
  status      TINYINT         NOT NULL DEFAULT 1,
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_customer_code (code),
  KEY idx_customer_name (name),
  CONSTRAINT ck_customer_settle CHECK (settle_type IN ('CASH','CREDIT'))
) ENGINE = InnoDB COMMENT = '机构客户';

CREATE TABLE drug (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code              VARCHAR(32)     NOT NULL,
  generic_name      VARCHAR(128)    NOT NULL COMMENT '通用名',
  trade_name        VARCHAR(128)    DEFAULT NULL COMMENT '商品名',
  spec              VARCHAR(64)     NOT NULL COMMENT '规格',
  dosage_form       VARCHAR(32)     NOT NULL COMMENT '剂型',
  manufacturer      VARCHAR(128)    NOT NULL COMMENT '生产企业',
  base_unit         VARCHAR(16)     NOT NULL COMMENT '基本单位，库存与单据唯一计量单位',
  storage_condition VARCHAR(64)     NOT NULL DEFAULT '常温' COMMENT '储存条件',
  is_prescription   TINYINT         NOT NULL DEFAULT 0,
  status            TINYINT         NOT NULL DEFAULT 1,
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_drug_code (code),
  KEY idx_drug_generic_name (generic_name),
  KEY idx_drug_manufacturer (manufacturer)
) ENGINE = InnoDB COMMENT = '药品品种';

CREATE TABLE drug_pack (
  id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  drug_id             BIGINT UNSIGNED NOT NULL,
  pack_unit           VARCHAR(16)     NOT NULL COMMENT '包装单位，如 盒/箱',
  factor              DECIMAL(14,3)   NOT NULL COMMENT '1 包装单位 = factor 基本单位',
  is_purchase_default TINYINT         NOT NULL DEFAULT 0,
  PRIMARY KEY (id),
  UNIQUE KEY uk_pack_drug_unit (drug_id, pack_unit),
  KEY idx_pack_drug (drug_id),
  CONSTRAINT fk_pack_drug FOREIGN KEY (drug_id) REFERENCES drug (id),
  CONSTRAINT ck_pack_factor CHECK (factor > 0)
) ENGINE = InnoDB COMMENT = '包装单位与换算';

CREATE TABLE warehouse (
  id     BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code   VARCHAR(32)     NOT NULL,
  name   VARCHAR(64)     NOT NULL,
  wtype  VARCHAR(20)     NOT NULL DEFAULT 'MAIN' COMMENT 'MAIN/RETURN/QUARANTINE',
  status TINYINT         NOT NULL DEFAULT 1,
  PRIMARY KEY (id),
  UNIQUE KEY uk_warehouse_code (code),
  CONSTRAINT ck_warehouse_type CHECK (wtype IN ('MAIN','RETURN','QUARANTINE'))
) ENGINE = InnoDB COMMENT = '仓库';

CREATE TABLE location (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  warehouse_id BIGINT UNSIGNED NOT NULL,
  code         VARCHAR(32)     NOT NULL COMMENT '库位码',
  name         VARCHAR(64)     NOT NULL,
  status       TINYINT         NOT NULL DEFAULT 1,
  PRIMARY KEY (id),
  UNIQUE KEY uk_location_code (warehouse_id, code),
  KEY idx_location_warehouse (warehouse_id),
  CONSTRAINT fk_location_warehouse FOREIGN KEY (warehouse_id) REFERENCES warehouse (id)
) ENGINE = InnoDB COMMENT = '库位';

-- -------------------------------------------------------------
-- 2. 采购与入库域
-- -------------------------------------------------------------

CREATE TABLE purchase_order (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_no     VARCHAR(32)     NOT NULL,
  supplier_id  BIGINT UNSIGNED NOT NULL,
  status       VARCHAR(20)     NOT NULL DEFAULT 'DRAFT'
               COMMENT 'DRAFT/SUBMITTED/PARTIAL/RECEIVED/CLOSED/CANCELLED',
  total_amount DECIMAL(14,2)   NOT NULL DEFAULT 0.00,
  remark       VARCHAR(255)    DEFAULT NULL,
  created_by   BIGINT UNSIGNED NOT NULL,
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_po_no (order_no),
  KEY idx_po_supplier (supplier_id, status, created_at),
  KEY idx_po_creator (created_by),
  CONSTRAINT fk_po_supplier FOREIGN KEY (supplier_id) REFERENCES supplier (id),
  CONSTRAINT fk_po_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT ck_po_status CHECK (status IN ('DRAFT','SUBMITTED','PARTIAL','RECEIVED','CLOSED','CANCELLED'))
) ENGINE = InnoDB COMMENT = '采购订单头';

CREATE TABLE purchase_order_item (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  po_id       BIGINT UNSIGNED NOT NULL,
  drug_id     BIGINT UNSIGNED NOT NULL,
  drug_name   VARCHAR(128)    NOT NULL COMMENT '下单时名称快照',
  drug_spec   VARCHAR(64)     NOT NULL COMMENT '下单时规格快照',
  base_unit   VARCHAR(16)     NOT NULL,
  pack_unit   VARCHAR(16)     DEFAULT NULL COMMENT '录入用包装单位',
  factor      DECIMAL(14,3)   NOT NULL DEFAULT 1.000,
  qty         DECIMAL(14,3)   NOT NULL COMMENT '采购数量（基本单位）',
  unit_price  DECIMAL(14,4)   NOT NULL COMMENT '包装单位单价（快照）',
  unit_cost   DECIMAL(14,4)   NOT NULL COMMENT '基本单位成本 = unit_price / factor',
  amount      DECIMAL(14,2)   NOT NULL,
  arrived_qty DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '累计到货量（基本单位）',
  remark      VARCHAR(255)    DEFAULT NULL,
  PRIMARY KEY (id),
  KEY idx_poi_po (po_id),
  KEY idx_poi_drug (drug_id),
  CONSTRAINT fk_poi_po FOREIGN KEY (po_id) REFERENCES purchase_order (id) ON DELETE CASCADE,
  CONSTRAINT fk_poi_drug FOREIGN KEY (drug_id) REFERENCES drug (id),
  CONSTRAINT ck_poi_qty CHECK (qty > 0),
  CONSTRAINT ck_poi_amount CHECK (amount >= 0),
  CONSTRAINT ck_poi_arrived CHECK (arrived_qty >= 0 AND arrived_qty <= qty)
) ENGINE = InnoDB COMMENT = '采购订单明细';

CREATE TABLE arrival (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  arrival_no VARCHAR(32)     NOT NULL,
  po_id      BIGINT UNSIGNED NOT NULL,
  arrived_at DATETIME        NOT NULL,
  status     VARCHAR(20)     NOT NULL DEFAULT 'PENDING' COMMENT 'PENDING/INSPECTED/CANCELLED',
  created_by BIGINT UNSIGNED NOT NULL,
  remark     VARCHAR(255)    DEFAULT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_arrival_no (arrival_no),
  KEY idx_arrival_po (po_id, status),
  KEY idx_arrival_creator (created_by),
  CONSTRAINT fk_arrival_po FOREIGN KEY (po_id) REFERENCES purchase_order (id),
  CONSTRAINT fk_arrival_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT ck_arrival_status CHECK (status IN ('PENDING','INSPECTED','CANCELLED'))
) ENGINE = InnoDB COMMENT = '到货登记（可多次到货）';

CREATE TABLE inbound (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  inbound_no   VARCHAR(32)     NOT NULL,
  arrival_id   BIGINT UNSIGNED NOT NULL,
  warehouse_id BIGINT UNSIGNED NOT NULL,
  status       VARCHAR(20)     NOT NULL DEFAULT 'DRAFT' COMMENT 'DRAFT/CONFIRMED/CANCELLED',
  created_by   BIGINT UNSIGNED NOT NULL,
  confirmed_by BIGINT UNSIGNED DEFAULT NULL,
  confirmed_at DATETIME        DEFAULT NULL,
  remark       VARCHAR(255)    DEFAULT NULL,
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
) ENGINE = InnoDB COMMENT = '验收入库单头';

CREATE TABLE batch (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  drug_id          BIGINT UNSIGNED NOT NULL,
  batch_no         VARCHAR(64)     NOT NULL COMMENT '生产批号',
  production_date  DATE            NOT NULL,
  expiry_date      DATE            NOT NULL COMMENT '有效期至（含当日）',
  supplier_id      BIGINT UNSIGNED NOT NULL,
  unit_cost        DECIMAL(14,4)   NOT NULL DEFAULT 0.0000 COMMENT '基本单位进价成本（首次入库）',
  status           VARCHAR(20)     NOT NULL DEFAULT 'NORMAL'
                   COMMENT 'NORMAL/QUARANTINE/EXPIRED/RECALLED/DISPOSED',
  first_inbound_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  created_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_batch_drug_no (drug_id, batch_no),
  KEY idx_batch_expiry (expiry_date, status),
  KEY idx_batch_supplier (supplier_id),
  CONSTRAINT fk_batch_drug FOREIGN KEY (drug_id) REFERENCES drug (id),
  CONSTRAINT fk_batch_supplier FOREIGN KEY (supplier_id) REFERENCES supplier (id),
  CONSTRAINT ck_batch_status CHECK (status IN ('NORMAL','QUARANTINE','EXPIRED','RECALLED','DISPOSED')),
  CONSTRAINT ck_batch_date CHECK (expiry_date > production_date)
) ENGINE = InnoDB COMMENT = '药品批次（追溯最小单元）';

CREATE TABLE inbound_item (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  inbound_id  BIGINT UNSIGNED NOT NULL,
  po_item_id  BIGINT UNSIGNED NOT NULL,
  batch_id    BIGINT UNSIGNED NOT NULL,
  location_id BIGINT UNSIGNED NOT NULL,
  qty         DECIMAL(14,3)   NOT NULL COMMENT '本次入库量（基本单位）',
  unit_cost   DECIMAL(14,4)   NOT NULL,
  qc_result   VARCHAR(10)     NOT NULL DEFAULT 'PASS' COMMENT 'PASS/FAIL',
  remark      VARCHAR(255)    DEFAULT NULL,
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
  CONSTRAINT ck_ii_qc CHECK (qc_result IN ('PASS','FAIL'))
) ENGINE = InnoDB COMMENT = '验收入库明细';

-- -------------------------------------------------------------
-- 3. 库存域
-- -------------------------------------------------------------

CREATE TABLE inventory (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  batch_id      BIGINT UNSIGNED NOT NULL,
  location_id   BIGINT UNSIGNED NOT NULL,
  qty_on_hand   DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '账面数量',
  qty_available DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '可售数量',
  qty_frozen    DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '冻结数量（待检/隔离/召回/过期）',
  version       INT UNSIGNED    NOT NULL DEFAULT 0,
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_inv_batch_loc (batch_id, location_id),
  KEY idx_inv_location (location_id),
  CONSTRAINT fk_inv_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_inv_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT ck_inv_available CHECK (qty_available >= 0),
  CONSTRAINT ck_inv_frozen CHECK (qty_frozen >= 0),
  CONSTRAINT ck_inv_onhand CHECK (qty_on_hand >= 0),
  CONSTRAINT ck_inv_balance CHECK (qty_on_hand = qty_available + qty_frozen)
) ENGINE = InnoDB COMMENT = '批次库位库存';

CREATE TABLE stock_ledger (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  ledger_no     VARCHAR(40)     NOT NULL,
  biz_type      VARCHAR(24)     NOT NULL,
  biz_no        VARCHAR(32)     NOT NULL COMMENT '来源单据号',
  biz_item_id   BIGINT UNSIGNED DEFAULT NULL,
  batch_id      BIGINT UNSIGNED NOT NULL,
  location_id   BIGINT UNSIGNED NOT NULL,
  direction     TINYINT         NOT NULL COMMENT '1 入库 -1 出库 0 内部转移',
  change_qty    DECIMAL(14,3)   NOT NULL COMMENT '变动量（正数）',
  balance_after DECIMAL(14,3)   NOT NULL COMMENT '变动后账面量',
  unit_cost     DECIMAL(14,4)   NOT NULL DEFAULT 0.0000,
  operator_id   BIGINT UNSIGNED DEFAULT NULL,
  idem_key      VARCHAR(120)    NOT NULL COMMENT '幂等键',
  remark        VARCHAR(255)    DEFAULT NULL,
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_ledger_no (ledger_no),
  UNIQUE KEY uk_ledger_idem (idem_key),
  KEY idx_ledger_batch (batch_id, created_at),
  KEY idx_ledger_biz (biz_type, biz_no),
  KEY idx_ledger_location (location_id),
  KEY idx_ledger_operator (operator_id),
  CONSTRAINT fk_ledger_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_ledger_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT fk_ledger_operator FOREIGN KEY (operator_id) REFERENCES sys_user (id),
  CONSTRAINT ck_ledger_direction CHECK (direction IN (1, -1, 0)),
  CONSTRAINT ck_ledger_qty CHECK (change_qty > 0),
  CONSTRAINT ck_ledger_type CHECK (biz_type IN
    ('PURCHASE_IN','SALE_OUT','SALE_RETURN_IN','RETURN_RELEASE','RETURN_ISOLATE',
     'RECALL_FREEZE','RECALL_RETURN_IN','RECALL_DISPOSE','ADJUST','EXPIRE'))
) ENGINE = InnoDB COMMENT = '库存流水（不可变台账）';

CREATE TABLE stock_adjust (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  adjust_no    VARCHAR(32)     NOT NULL,
  batch_id     BIGINT UNSIGNED NOT NULL,
  location_id  BIGINT UNSIGNED NOT NULL,
  adjust_qty   DECIMAL(14,3)   NOT NULL COMMENT '正数盘盈，负数盘亏',
  reason       VARCHAR(255)    NOT NULL,
  status       VARCHAR(20)     NOT NULL DEFAULT 'DRAFT' COMMENT 'DRAFT/CONFIRMED',
  created_by   BIGINT UNSIGNED NOT NULL,
  confirmed_by BIGINT UNSIGNED DEFAULT NULL,
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_adjust_no (adjust_no),
  KEY idx_adjust_batch (batch_id),
  KEY idx_adjust_location (location_id),
  KEY idx_adjust_creator (created_by),
  KEY idx_adjust_confirmer (confirmed_by),
  CONSTRAINT fk_adjust_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_adjust_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT fk_adjust_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT fk_adjust_confirmer FOREIGN KEY (confirmed_by) REFERENCES sys_user (id),
  CONSTRAINT ck_adjust_status CHECK (status IN ('DRAFT','CONFIRMED')),
  CONSTRAINT ck_adjust_qty CHECK (adjust_qty <> 0)
) ENGINE = InnoDB COMMENT = '盘点调整单';

-- -------------------------------------------------------------
-- 4. 销售与退货域
-- -------------------------------------------------------------

CREATE TABLE sales_order (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_no     VARCHAR(32)     NOT NULL,
  customer_id  BIGINT UNSIGNED NOT NULL,
  status       VARCHAR(20)     NOT NULL DEFAULT 'NEW'
               COMMENT 'NEW/ALLOCATED/PARTIAL/SHIPPED/CLOSED/CANCELLED',
  total_amount DECIMAL(14,2)   NOT NULL DEFAULT 0.00,
  remark       VARCHAR(255)    DEFAULT NULL,
  created_by   BIGINT UNSIGNED NOT NULL,
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_so_no (order_no),
  KEY idx_so_customer (customer_id, status, created_at),
  KEY idx_so_creator (created_by),
  CONSTRAINT fk_so_customer FOREIGN KEY (customer_id) REFERENCES customer (id),
  CONSTRAINT fk_so_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT ck_so_status CHECK (status IN ('NEW','ALLOCATED','PARTIAL','SHIPPED','CLOSED','CANCELLED'))
) ENGINE = InnoDB COMMENT = '销售订单头';

CREATE TABLE sales_order_item (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  so_id        BIGINT UNSIGNED NOT NULL,
  drug_id      BIGINT UNSIGNED NOT NULL,
  batch_id     BIGINT UNSIGNED NOT NULL COMMENT '下单指定批次',
  location_id  BIGINT UNSIGNED DEFAULT NULL,
  drug_name    VARCHAR(128)    NOT NULL,
  drug_spec    VARCHAR(64)     NOT NULL,
  base_unit    VARCHAR(16)     NOT NULL,
  qty          DECIMAL(14,3)   NOT NULL,
  unit_price   DECIMAL(14,4)   NOT NULL,
  amount       DECIMAL(14,2)   NOT NULL,
  shipped_qty  DECIMAL(14,3)   NOT NULL DEFAULT 0.000,
  returned_qty DECIMAL(14,3)   NOT NULL DEFAULT 0.000,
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
  CONSTRAINT ck_soi_shipped CHECK (shipped_qty >= 0 AND shipped_qty <= qty),
  CONSTRAINT ck_soi_returned CHECK (returned_qty >= 0 AND returned_qty <= shipped_qty)
) ENGINE = InnoDB COMMENT = '销售订单明细（批次级）';

CREATE TABLE delivery (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  delivery_no VARCHAR(32)     NOT NULL,
  so_id       BIGINT UNSIGNED NOT NULL,
  status      VARCHAR(20)     NOT NULL DEFAULT 'DRAFT' COMMENT 'DRAFT/CONFIRMED/CANCELLED',
  operator_id BIGINT UNSIGNED NOT NULL,
  shipped_at  DATETIME        DEFAULT NULL,
  remark      VARCHAR(255)    DEFAULT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_delivery_no (delivery_no),
  KEY idx_delivery_so (so_id),
  KEY idx_delivery_operator (operator_id),
  CONSTRAINT fk_delivery_so FOREIGN KEY (so_id) REFERENCES sales_order (id),
  CONSTRAINT fk_delivery_operator FOREIGN KEY (operator_id) REFERENCES sys_user (id),
  CONSTRAINT ck_delivery_status CHECK (status IN ('DRAFT','CONFIRMED','CANCELLED'))
) ENGINE = InnoDB COMMENT = '出库单头';

CREATE TABLE delivery_item (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  delivery_id BIGINT UNSIGNED NOT NULL,
  so_item_id  BIGINT UNSIGNED NOT NULL,
  batch_id    BIGINT UNSIGNED NOT NULL,
  location_id BIGINT UNSIGNED NOT NULL,
  qty         DECIMAL(14,3)   NOT NULL,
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
) ENGINE = InnoDB COMMENT = '出库明细';

CREATE TABLE sales_return (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  return_no   VARCHAR(32)     NOT NULL,
  so_id       BIGINT UNSIGNED NOT NULL,
  so_item_id  BIGINT UNSIGNED NOT NULL,
  customer_id BIGINT UNSIGNED NOT NULL,
  batch_id    BIGINT UNSIGNED NOT NULL,
  location_id BIGINT UNSIGNED DEFAULT NULL COMMENT '退回入库库位',
  qty         DECIMAL(14,3)   NOT NULL,
  unit_price  DECIMAL(14,4)   NOT NULL COMMENT '原销售单价快照',
  amount      DECIMAL(14,2)   NOT NULL,
  reason      VARCHAR(255)    NOT NULL,
  status      VARCHAR(20)     NOT NULL DEFAULT 'PENDING_QC'
              COMMENT 'PENDING_QC/PASSED/REJECTED/CLOSED',
  created_by  BIGINT UNSIGNED NOT NULL,
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_return_no (return_no),
  KEY idx_sr_soitem (so_item_id),
  KEY idx_sr_batch (batch_id),
  KEY idx_sr_customer (customer_id, status),
  KEY idx_sr_location (location_id),
  KEY idx_sr_creator (created_by),
  CONSTRAINT fk_sr_so FOREIGN KEY (so_id) REFERENCES sales_order (id),
  CONSTRAINT fk_sr_soitem FOREIGN KEY (so_item_id) REFERENCES sales_order_item (id),
  CONSTRAINT fk_sr_customer FOREIGN KEY (customer_id) REFERENCES customer (id),
  CONSTRAINT fk_sr_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_sr_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT fk_sr_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT ck_sr_qty CHECK (qty > 0),
  CONSTRAINT ck_sr_status CHECK (status IN ('PENDING_QC','PASSED','REJECTED','CLOSED'))
) ENGINE = InnoDB COMMENT = '销售退货（按原销售明细行）';

CREATE TABLE return_inspection (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  return_id    BIGINT UNSIGNED NOT NULL,
  inspector_id BIGINT UNSIGNED NOT NULL,
  result       VARCHAR(10)     NOT NULL COMMENT 'PASS/FAIL',
  conclusion   VARCHAR(255)    NOT NULL,
  inspected_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_inspect_return (return_id),
  KEY idx_inspect_user (inspector_id),
  CONSTRAINT fk_inspect_return FOREIGN KEY (return_id) REFERENCES sales_return (id),
  CONSTRAINT fk_inspect_user FOREIGN KEY (inspector_id) REFERENCES sys_user (id),
  CONSTRAINT ck_inspect_result CHECK (result IN ('PASS','FAIL'))
) ENGINE = InnoDB COMMENT = '退货质检（每次退货只裁决一次，保证幂等）';

-- -------------------------------------------------------------
-- 5. 召回与财务域
-- -------------------------------------------------------------

CREATE TABLE recall (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  recall_no  VARCHAR(32)     NOT NULL,
  batch_id   BIGINT UNSIGNED NOT NULL,
  reason     VARCHAR(255)    NOT NULL,
  level      VARCHAR(2)      NOT NULL DEFAULT 'B' COMMENT 'A/B/C',
  status     VARCHAR(20)     NOT NULL DEFAULT 'INITIATED'
             COMMENT 'INITIATED/NOTIFYING/RETURNING/CLOSED/CANCELLED',
  created_by BIGINT UNSIGNED NOT NULL,
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  closed_at  DATETIME        DEFAULT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_recall_no (recall_no),
  KEY idx_recall_batch (batch_id, status),
  KEY idx_recall_creator (created_by),
  CONSTRAINT fk_recall_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_recall_creator FOREIGN KEY (created_by) REFERENCES sys_user (id),
  CONSTRAINT ck_recall_level CHECK (level IN ('A','B','C')),
  CONSTRAINT ck_recall_status CHECK (status IN ('INITIATED','NOTIFYING','RETURNING','CLOSED','CANCELLED'))
) ENGINE = InnoDB COMMENT = '批次召回单';

CREATE TABLE recall_notice (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  recall_id      BIGINT UNSIGNED NOT NULL,
  customer_id    BIGINT UNSIGNED NOT NULL,
  notified_qty   DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '该客户已购入该批次数量',
  notified_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  confirm_status VARCHAR(20)     NOT NULL DEFAULT 'NOTIFIED'
                 COMMENT 'NOTIFIED/CONFIRMED/RETURNED/CLOSED',
  PRIMARY KEY (id),
  UNIQUE KEY uk_notice_recall_customer (recall_id, customer_id),
  KEY idx_notice_customer (customer_id),
  CONSTRAINT fk_notice_recall FOREIGN KEY (recall_id) REFERENCES recall (id),
  CONSTRAINT fk_notice_customer FOREIGN KEY (customer_id) REFERENCES customer (id),
  CONSTRAINT ck_notice_status CHECK (confirm_status IN ('NOTIFIED','CONFIRMED','RETURNED','CLOSED'))
) ENGINE = InnoDB COMMENT = '召回客户通知（幂等：一召回一客户唯一）';

CREATE TABLE recall_return (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  recall_id    BIGINT UNSIGNED NOT NULL,
  notice_id    BIGINT UNSIGNED NOT NULL,
  customer_id  BIGINT UNSIGNED NOT NULL,
  qty          DECIMAL(14,3)   NOT NULL,
  location_id  BIGINT UNSIGNED NOT NULL,
  received_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  disposed_qty DECIMAL(14,3)   NOT NULL DEFAULT 0.000,
  status       VARCHAR(20)     NOT NULL DEFAULT 'RECEIVED' COMMENT 'RECEIVED/DISPOSED',
  PRIMARY KEY (id),
  KEY idx_rr_recall (recall_id),
  KEY idx_rr_notice (notice_id),
  KEY idx_rr_customer (customer_id),
  KEY idx_rr_location (location_id),
  CONSTRAINT fk_rr_recall FOREIGN KEY (recall_id) REFERENCES recall (id),
  CONSTRAINT fk_rr_notice FOREIGN KEY (notice_id) REFERENCES recall_notice (id),
  CONSTRAINT fk_rr_customer FOREIGN KEY (customer_id) REFERENCES customer (id),
  CONSTRAINT fk_rr_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT ck_rr_qty CHECK (qty > 0),
  CONSTRAINT ck_rr_disposed CHECK (disposed_qty >= 0 AND disposed_qty <= qty),
  CONSTRAINT ck_rr_status CHECK (status IN ('RECEIVED','DISPOSED'))
) ENGINE = InnoDB COMMENT = '召回退回登记';

CREATE TABLE recall_disposal (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  recall_id   BIGINT UNSIGNED NOT NULL,
  return_id   BIGINT UNSIGNED DEFAULT NULL,
  method      VARCHAR(20)     NOT NULL COMMENT 'DESTROY/RETURN_SUPPLIER/RELEASE',
  qty         DECIMAL(14,3)   NOT NULL,
  operator_id BIGINT UNSIGNED NOT NULL,
  disposed_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_disposal_return_method (return_id, method),
  KEY idx_disposal_recall (recall_id),
  KEY idx_disposal_operator (operator_id),
  CONSTRAINT fk_disposal_recall FOREIGN KEY (recall_id) REFERENCES recall (id),
  CONSTRAINT fk_disposal_return FOREIGN KEY (return_id) REFERENCES recall_return (id),
  CONSTRAINT fk_disposal_operator FOREIGN KEY (operator_id) REFERENCES sys_user (id),
  CONSTRAINT ck_disposal_method CHECK (method IN ('DESTROY','RETURN_SUPPLIER','RELEASE')),
  CONSTRAINT ck_disposal_qty CHECK (qty > 0)
) ENGINE = InnoDB COMMENT = '召回处置（幂等：退回单+方式唯一）';

CREATE TABLE receivable (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  receivable_no   VARCHAR(32)     NOT NULL,
  customer_id     BIGINT UNSIGNED NOT NULL,
  source_type     VARCHAR(20)     NOT NULL COMMENT 'SALES 销售出库 / RETURN 退货冲减',
  source_id       BIGINT UNSIGNED NOT NULL,
  amount          DECIMAL(14,2)   NOT NULL,
  received_amount DECIMAL(14,2)   NOT NULL DEFAULT 0.00,
  status          VARCHAR(20)     NOT NULL DEFAULT 'OPEN' COMMENT 'OPEN/PARTIAL/CLOSED/CANCELLED',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_recv_no (receivable_no),
  UNIQUE KEY uk_recv_source (source_type, source_id),
  KEY idx_recv_customer (customer_id, status, created_at),
  CONSTRAINT fk_recv_customer FOREIGN KEY (customer_id) REFERENCES customer (id),
  CONSTRAINT ck_recv_amount CHECK (amount >= 0),
  CONSTRAINT ck_recv_received CHECK (received_amount >= 0 AND received_amount <= amount),
  CONSTRAINT ck_recv_status CHECK (status IN ('OPEN','PARTIAL','CLOSED','CANCELLED'))
) ENGINE = InnoDB COMMENT = '应收单';

CREATE TABLE receipt (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  receipt_no    VARCHAR(32)     NOT NULL,
  receivable_id BIGINT UNSIGNED NOT NULL,
  amount        DECIMAL(14,2)   NOT NULL,
  method        VARCHAR(20)     NOT NULL DEFAULT 'BANK' COMMENT 'BANK/CASH/OFFSET',
  received_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  operator_id   BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_receipt_no (receipt_no),
  KEY idx_receipt_recv (receivable_id),
  KEY idx_receipt_operator (operator_id),
  CONSTRAINT fk_receipt_recv FOREIGN KEY (receivable_id) REFERENCES receivable (id),
  CONSTRAINT fk_receipt_operator FOREIGN KEY (operator_id) REFERENCES sys_user (id),
  CONSTRAINT ck_receipt_amount CHECK (amount > 0),
  CONSTRAINT ck_receipt_method CHECK (method IN ('BANK','CASH','OFFSET'))
) ENGINE = InnoDB COMMENT = '实收登记';

-- -------------------------------------------------------------
-- 6. 审计域
-- -------------------------------------------------------------

CREATE TABLE audit_log (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id     BIGINT UNSIGNED DEFAULT NULL,
  action      VARCHAR(64)     NOT NULL,
  target_type VARCHAR(32)     NOT NULL,
  target_id   BIGINT UNSIGNED DEFAULT NULL,
  detail      TEXT            DEFAULT NULL,
  ip          VARCHAR(64)     DEFAULT NULL,
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_audit_user (user_id, created_at),
  KEY idx_audit_target (target_type, target_id),
  CONSTRAINT fk_audit_user FOREIGN KEY (user_id) REFERENCES sys_user (id)
) ENGINE = InnoDB COMMENT = '关键操作日志';

CREATE TABLE price_change_log (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  drug_id    BIGINT UNSIGNED NOT NULL,
  field_name VARCHAR(32)     NOT NULL,
  old_value  VARCHAR(128)    DEFAULT NULL,
  new_value  VARCHAR(128)    DEFAULT NULL,
  changed_by BIGINT UNSIGNED NOT NULL,
  changed_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_pcl_drug (drug_id, changed_at),
  KEY idx_pcl_user (changed_by),
  CONSTRAINT fk_pcl_drug FOREIGN KEY (drug_id) REFERENCES drug (id),
  CONSTRAINT fk_pcl_user FOREIGN KEY (changed_by) REFERENCES sys_user (id)
) ENGINE = InnoDB COMMENT = '药品名称/价格变更日志';

-- -------------------------------------------------------------
-- 7. 视图
-- -------------------------------------------------------------

CREATE OR REPLACE VIEW v_batch_stock AS
SELECT b.id                     AS batch_id,
       b.drug_id                AS drug_id,
       d.code                   AS drug_code,
       d.generic_name           AS generic_name,
       d.trade_name             AS trade_name,
       d.spec                   AS spec,
       d.base_unit              AS base_unit,
       b.batch_no               AS batch_no,
       b.production_date        AS production_date,
       b.expiry_date            AS expiry_date,
       b.status                 AS batch_status,
       b.unit_cost              AS unit_cost,
       s.id                     AS supplier_id,
       s.name                   AS supplier_name,
       COALESCE(SUM(i.qty_on_hand), 0)   AS qty_on_hand,
       COALESCE(SUM(i.qty_available), 0) AS qty_available,
       COALESCE(SUM(i.qty_frozen), 0)    AS qty_frozen,
       DATEDIFF(b.expiry_date, CURDATE()) AS days_to_expiry,
       CASE
         WHEN b.expiry_date < CURDATE() THEN 'EXPIRED'
         WHEN DATEDIFF(b.expiry_date, CURDATE()) <= 90 THEN 'EXPIRING'
         ELSE 'NORMAL'
       END                      AS expiry_flag
FROM batch b
JOIN drug d     ON d.id = b.drug_id
JOIN supplier s ON s.id = b.supplier_id
LEFT JOIN inventory i ON i.batch_id = b.id
GROUP BY b.id, b.drug_id, d.code, d.generic_name, d.trade_name, d.spec, d.base_unit,
         b.batch_no, b.production_date, b.expiry_date, b.status, b.unit_cost, s.id, s.name;

CREATE OR REPLACE VIEW v_expiring_batch AS
SELECT *
FROM v_batch_stock
WHERE expiry_flag IN ('EXPIRING', 'EXPIRED')
  AND qty_on_hand > 0;

CREATE OR REPLACE VIEW v_drug_stock AS
SELECT d.id AS drug_id,
       d.code AS drug_code,
       d.generic_name,
       d.spec,
       d.base_unit,
       COUNT(DISTINCT b.id)                AS batch_count,
       COALESCE(SUM(i.qty_on_hand), 0)     AS qty_on_hand,
       COALESCE(SUM(i.qty_available), 0)   AS qty_available,
       COALESCE(SUM(i.qty_frozen), 0)      AS qty_frozen
FROM drug d
LEFT JOIN batch b     ON b.drug_id = d.id
LEFT JOIN inventory i ON i.batch_id = b.id
GROUP BY d.id, d.code, d.generic_name, d.spec, d.base_unit;

CREATE OR REPLACE VIEW v_receivable_status AS
SELECT r.id AS receivable_id,
       r.receivable_no,
       r.customer_id,
       c.name AS customer_name,
       r.source_type,
       r.source_id,
       r.amount,
       r.received_amount,
       r.amount - r.received_amount AS outstanding,
       r.status,
       r.created_at
FROM receivable r
JOIN customer c ON c.id = r.customer_id;

CREATE OR REPLACE VIEW v_batch_flow AS
SELECT l.id,
       l.ledger_no,
       l.biz_type,
       l.biz_no,
       l.batch_id,
       b.batch_no,
       b.drug_id,
       d.generic_name,
       l.location_id,
       w.name  AS warehouse_name,
       loc.code AS location_code,
       l.direction,
       l.change_qty,
       l.balance_after,
       l.unit_cost,
       l.operator_id,
       u.real_name AS operator_name,
       l.remark,
       l.created_at
FROM stock_ledger l
JOIN batch b         ON b.id = l.batch_id
JOIN drug d          ON d.id = b.drug_id
JOIN location loc    ON loc.id = l.location_id
JOIN warehouse w     ON w.id = loc.warehouse_id
LEFT JOIN sys_user u ON u.id = l.operator_id;

-- -------------------------------------------------------------
-- 8. 存储过程：过期批次自动冻结
-- 业务口径：有效期当天仍可售，次日起过期；可售量转冻结，账面量不变
-- -------------------------------------------------------------

DELIMITER $$

CREATE PROCEDURE sp_expire_batches()
BEGIN
  DECLARE v_done  INT DEFAULT 0;
  DECLARE v_batch BIGINT UNSIGNED;
  DECLARE v_loc   BIGINT UNSIGNED;
  DECLARE v_avail DECIMAL(14,3);
  DECLARE v_onhand DECIMAL(14,3);

  DECLARE cur CURSOR FOR
    SELECT i.batch_id, i.location_id, i.qty_available, i.qty_on_hand
    FROM inventory i
    JOIN batch b ON b.id = i.batch_id
    WHERE b.status = 'NORMAL'
      AND b.expiry_date < CURDATE()
      AND i.qty_available > 0;

  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  START TRANSACTION;

  OPEN cur;
  read_loop: LOOP
    FETCH cur INTO v_batch, v_loc, v_avail, v_onhand;
    IF v_done = 1 THEN
      LEAVE read_loop;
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
      (CONCAT('LG', DATE_FORMAT(NOW(), '%Y%m%d%H%i%s'), v_batch, v_loc),
       'EXPIRE', 'AUTO-EXPIRE', v_batch, v_loc, 0,
       v_avail, v_onhand, 0.0000, NULL,
       CONCAT('EXPIRE:', v_batch, ':', v_loc, ':', CURDATE()),
       '过期自动冻结可售量');
  END LOOP;
  CLOSE cur;

  UPDATE batch
     SET status = 'EXPIRED'
   WHERE status = 'NORMAL'
     AND expiry_date < CURDATE()
     AND id NOT IN (SELECT batch_id FROM inventory WHERE qty_available > 0);

  COMMIT;
END$$

DELIMITER ;

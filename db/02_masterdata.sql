USE med_trace;

DROP TABLE IF EXISTS location;
DROP TABLE IF EXISTS drug_pack;
DROP TABLE IF EXISTS warehouse;
DROP TABLE IF EXISTS drug;
DROP TABLE IF EXISTS customer;
DROP TABLE IF EXISTS supplier;


CREATE TABLE supplier (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  code       VARCHAR(32)     NOT NULL COMMENT '供应商编码',
  name       VARCHAR(128)    NOT NULL COMMENT '供应商名称',
  contact    VARCHAR(50)     DEFAULT NULL COMMENT '联系人',
  phone      VARCHAR(32)     DEFAULT NULL COMMENT '联系电话',
  address    VARCHAR(255)    DEFAULT NULL COMMENT '地址',
  status     TINYINT         NOT NULL DEFAULT 1 COMMENT '1 合作中 0 停用',
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_supplier_code (code),
  KEY idx_supplier_name (name)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '供应商';

CREATE TABLE customer (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  code        VARCHAR(32)     NOT NULL COMMENT '客户编码',
  name        VARCHAR(128)    NOT NULL COMMENT '客户名称',
  contact     VARCHAR(50)     DEFAULT NULL COMMENT '联系人',
  phone       VARCHAR(32)     DEFAULT NULL COMMENT '联系电话',
  address     VARCHAR(255)    DEFAULT NULL COMMENT '地址',
  settle_type VARCHAR(20)     NOT NULL DEFAULT 'CREDIT' COMMENT 'CASH 现结 / CREDIT 账期',
  status      TINYINT         NOT NULL DEFAULT 1 COMMENT '1 合作中 0 停用',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_customer_code (code),
  KEY idx_customer_name (name),
  CONSTRAINT ck_customer_settle CHECK (settle_type IN ('CASH','CREDIT'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '机构客户';

CREATE TABLE drug (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  code              VARCHAR(32)     NOT NULL COMMENT '药品编码',
  generic_name      VARCHAR(128)    NOT NULL COMMENT '通用名',
  trade_name        VARCHAR(128)    DEFAULT NULL COMMENT '商品名',
  spec              VARCHAR(64)     NOT NULL COMMENT '规格',
  dosage_form       VARCHAR(32)     NOT NULL COMMENT '剂型',
  manufacturer      VARCHAR(128)    NOT NULL COMMENT '生产企业',
  base_unit         VARCHAR(16)     NOT NULL COMMENT '基本单位（库存唯一计量单位）',
  storage_condition VARCHAR(64)     NOT NULL DEFAULT '常温' COMMENT '储存条件',
  is_prescription   TINYINT         NOT NULL DEFAULT 0 COMMENT '1 处方药 0 非处方药',
  status            TINYINT         NOT NULL DEFAULT 1 COMMENT '1 在营 0 停用',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                                    ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_drug_code (code),
  KEY idx_drug_generic_name (generic_name),
  KEY idx_drug_manufacturer (manufacturer)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '药品品种';


CREATE TABLE drug_pack (
  id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  drug_id             BIGINT UNSIGNED NOT NULL COMMENT '所属药品',
  pack_unit           VARCHAR(16)     NOT NULL COMMENT '包装单位，如 盒/箱',
  factor              DECIMAL(14,3)   NOT NULL COMMENT '1 包装单位 = factor 个基本单位',
  is_purchase_default TINYINT         NOT NULL DEFAULT 0 COMMENT '是否采购默认单位',
  PRIMARY KEY (id),
  UNIQUE KEY uk_pack_drug_unit (drug_id, pack_unit),
  KEY idx_pack_drug (drug_id),
  CONSTRAINT fk_pack_drug FOREIGN KEY (drug_id) REFERENCES drug (id),
  CONSTRAINT ck_pack_factor CHECK (factor > 0)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '包装单位与换算';


CREATE TABLE warehouse (
  id     BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  code   VARCHAR(32)     NOT NULL COMMENT '仓库编码',
  name   VARCHAR(64)     NOT NULL COMMENT '仓库名称',
  wtype  VARCHAR(20)     NOT NULL DEFAULT 'MAIN' COMMENT 'MAIN 主仓 / RETURN 退货仓 / QUARANTINE 隔离仓',
  status TINYINT         NOT NULL DEFAULT 1 COMMENT '1 启用 0 停用',
  PRIMARY KEY (id),
  UNIQUE KEY uk_warehouse_code (code),
  CONSTRAINT ck_warehouse_type CHECK (wtype IN ('MAIN','RETURN','QUARANTINE'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '仓库';


CREATE TABLE location (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  warehouse_id BIGINT UNSIGNED NOT NULL COMMENT '所属仓库',
  code         VARCHAR(32)     NOT NULL COMMENT '库位码',
  name         VARCHAR(64)     NOT NULL COMMENT '库位名称',
  status       TINYINT         NOT NULL DEFAULT 1 COMMENT '1 启用 0 停用',
  PRIMARY KEY (id),
  UNIQUE KEY uk_location_code (warehouse_id, code),
  KEY idx_location_warehouse (warehouse_id),
  CONSTRAINT fk_location_warehouse FOREIGN KEY (warehouse_id) REFERENCES warehouse (id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '库位';



INSERT INTO supplier (code, name, contact, phone, address) VALUES
('SUP001', '华北医药集团', '王经理', '010-88001001', '北京市朝阳区建国路 88 号'),
('SUP002', '康泰药业股份', '刘经理', '0311-86002002', '石家庄市高新区药谷路 12 号'),
('SUP003', '华仁医疗用品', '陈经理', '021-66003003', '上海市浦东新区张江路 66 号');

INSERT INTO customer (code, name, contact, phone, address, settle_type) VALUES
('CUS001', '市第一人民医院', '张主任', '010-77001001', '北京市西城区复兴门内大街 1 号', 'CREDIT'),
('CUS002', '仁和连锁药房',   '李店长', '010-77002002', '北京市海淀区中关村大街 5 号',   'CASH');

INSERT INTO drug (code, generic_name, trade_name, spec, dosage_form, manufacturer, base_unit, storage_condition, is_prescription) VALUES
('D001', '阿莫西林胶囊',     '阿莫仙', '0.25g*24粒/盒',  '胶囊剂', '华北制药',   '盒', '常温', 1),
('D002', '布洛芬缓释胶囊',   '芬必得', '0.3g*20粒/盒',   '胶囊剂', '中美史克',   '盒', '常温', 0),
('D005', '氯化钠注射液',     '生理盐水', '250ml/瓶',     '注射剂', '华仁医疗',   '瓶', '阴凉', 1);

INSERT INTO drug_pack (drug_id, pack_unit, factor, is_purchase_default) VALUES
(1, '盒', 1,   1), (1, '箱', 200, 0),
(2, '盒', 1,   1), (2, '箱', 200, 0),
(3, '瓶', 1,   1), (3, '箱', 20,  0);

INSERT INTO warehouse (code, name, wtype) VALUES
('WH01', '主仓',       'MAIN'),
('WH02', '退货隔离仓', 'QUARANTINE');

INSERT INTO location (warehouse_id, code, name) VALUES
(1, 'A-01', '主仓常温一区'),
(1, 'A-02', '主仓常温二区'),
(1, 'A-03', '主仓阴凉区'),
(2, 'B-01', '隔离待处置区');
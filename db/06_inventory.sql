USE med_trace;

DROP TABLE IF EXISTS stock_ledger;
DROP TABLE IF EXISTS inventory;


CREATE TABLE inventory (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  batch_id      BIGINT UNSIGNED NOT NULL COMMENT '批次',
  location_id   BIGINT UNSIGNED NOT NULL COMMENT '库位',
  qty_on_hand   DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '账面数量',
  qty_available DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '可售数量',
  qty_frozen    DECIMAL(14,3)   NOT NULL DEFAULT 0.000 COMMENT '冻结数量（待检/隔离/召回/过期）',
  version       INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '乐观锁版本',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                                ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_inv_batch_loc (batch_id, location_id),
  KEY idx_inv_location (location_id),
  CONSTRAINT fk_inv_batch FOREIGN KEY (batch_id) REFERENCES batch (id),
  CONSTRAINT fk_inv_location FOREIGN KEY (location_id) REFERENCES location (id),
  CONSTRAINT ck_inv_onhand CHECK (qty_on_hand >= 0),
  CONSTRAINT ck_inv_available CHECK (qty_available >= 0),
  CONSTRAINT ck_inv_frozen CHECK (qty_frozen >= 0),
  CONSTRAINT ck_inv_balance CHECK (qty_on_hand = qty_available + qty_frozen)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '批次库位库存';

CREATE TABLE stock_ledger (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  ledger_no     VARCHAR(40)     NOT NULL COMMENT '流水号',
  biz_type      VARCHAR(24)     NOT NULL COMMENT '业务类型',
  biz_no        VARCHAR(32)     NOT NULL COMMENT '来源单据号',
  biz_item_id   BIGINT UNSIGNED DEFAULT NULL COMMENT '来源单据明细行',
  batch_id      BIGINT UNSIGNED NOT NULL COMMENT '批次',
  location_id   BIGINT UNSIGNED NOT NULL COMMENT '库位',
  direction     TINYINT         NOT NULL COMMENT '1 入库 / -1 出库 / 0 内部转移',
  change_qty    DECIMAL(14,3)   NOT NULL COMMENT '变动量（正数）',
  balance_after DECIMAL(14,3)   NOT NULL COMMENT '变动后账面量',
  unit_cost     DECIMAL(14,4)   NOT NULL DEFAULT 0.0000 COMMENT '单位成本',
  operator_id   BIGINT UNSIGNED DEFAULT NULL COMMENT '操作人',
  idem_key      VARCHAR(120)    NOT NULL COMMENT '幂等键：同一业务动作只允许写一次',
  remark        VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '发生时间',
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
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '库存流水';


INSERT INTO inventory (batch_id, location_id, qty_on_hand, qty_available, qty_frozen, version) VALUES
(1, 1, 350.000, 350.000, 0.000, 1),
(2, 1, 150.000, 150.000, 0.000, 1);

INSERT INTO stock_ledger
(ledger_no, biz_type, biz_no, biz_item_id, batch_id, location_id, direction,
 change_qty, balance_after, unit_cost, operator_id, idem_key, remark, created_at) VALUES
('LG20260001','PURCHASE_IN','IN20260101',1,1,1, 1, 350.000, 350.000, 8.5000, 3, 'PIN:IN20260101:1:1', '验收入库', DATE_SUB(NOW(), INTERVAL 118 DAY)),
('LG20260002','PURCHASE_IN','IN20260101',2,2,1, 1, 150.000, 150.000, 8.8000, 3, 'PIN:IN20260101:2:1', '验收入库', DATE_SUB(NOW(), INTERVAL 118 DAY));
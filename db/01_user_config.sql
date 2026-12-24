CREATE DATABASE IF NOT EXISTS med_trace
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE med_trace;

DROP TABLE IF EXISTS sys_config;
DROP TABLE IF EXISTS sys_user;

CREATE TABLE sys_user (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  username      VARCHAR(50)     NOT NULL COMMENT '登录账号',
  password_hash VARCHAR(100)    NOT NULL COMMENT '密码散列',
  real_name     VARCHAR(50)     NOT NULL COMMENT '真实姓名',
  role_code     VARCHAR(20)     NOT NULL COMMENT '角色码',
  status        TINYINT         NOT NULL DEFAULT 1 COMMENT '1 启用 0 停用',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                                ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_sys_user_username (username),
  CONSTRAINT ck_sys_user_role
    CHECK (role_code IN ('PURCHASER','WAREHOUSE','SALES','QA','ADMIN'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '系统用户';

CREATE TABLE sys_config (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  config_key   VARCHAR(64)     NOT NULL COMMENT '配置键',
  config_value VARCHAR(255)    NOT NULL COMMENT '配置值',
  remark       VARCHAR(255)    DEFAULT NULL COMMENT '备注',
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                               ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_sys_config_key (config_key)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '业务配置';

-- 演示账号：口令统一为 123456，存 bcrypt 散列（固定 60 字符）
INSERT INTO sys_user (username, password_hash, real_name, role_code, status) VALUES
('admin',    '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '系统管理员', 'ADMIN',     1),
('caigou',   '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '赵采购',     'PURCHASER', 1),
('cangku',   '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '钱仓管',     'WAREHOUSE', 1),
('xiaoshou', '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '孙销售',     'SALES',     1),
('zhijian',  '$2b$10$rIaTGcYpRtqp0TXNzjxBXumFvAEhDYov2tb3YzAZmHCz10vwL0.w6', '李质检',     'QA',        1);

INSERT INTO sys_config (config_key, config_value, remark) VALUES
('system_name', '医疗追溯系统', '系统名称'),
('expiring_days', '90', '临期阈值：距有效期 ≤ 90 天为临期'),
('sale_on_expiry_day', '1', '有效期当天是否可售：1 可售 0 不可售'),
('return_restock_min_days', '90', '退货质检合格回可售所需剩余效期天数');

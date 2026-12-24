# 02 概念结构设计

## 1. 设计方法

先识别业务对象，再抽取实体与联系，最后按业务域聚类成五组：**主数据、采购入库、库存、销售退货、召回与财务**。实体命名遵循"单一职责、可追溯、不冗余"：
- 批次是追溯最小单位，所有库存与单据都指向批次而非仅药品；
- 单据采用"单头 + 明细"结构，明细承载药品、批次、数量与价格快照；
- 库存与流水分离：`INVENTORY` 是账面余额，`STOCK_LEDGER` 是逐笔变动，二者必须能对平。

## 2. 全局实体联系图

```mermaid
erDiagram
  SUPPLIER ||--o{ PURCHASE_ORDER : 供货
  SUPPLIER ||--o{ BATCH : 来源
  DRUG ||--o{ DRUG_PACK : 包装
  DRUG ||--o{ BATCH : 分批
  DRUG ||--o{ PO_ITEM : 采购
  DRUG ||--o{ SO_ITEM : 销售
  PURCHASE_ORDER ||--|{ PO_ITEM : 含
  PURCHASE_ORDER ||--o{ ARRIVAL : 到货
  ARRIVAL ||--o| INBOUND : 验收
  INBOUND ||--|{ INBOUND_ITEM : 含
  PO_ITEM ||--o{ INBOUND_ITEM : 入库明细
  INBOUND_ITEM }o--|| BATCH : 形成
  BATCH ||--o{ INVENTORY : 库位库存
  LOCATION ||--o{ INVENTORY : 存放
  WAREHOUSE ||--|{ LOCATION : 划分
  BATCH ||--o{ STOCK_LEDGER : 流水
  CUSTOMER ||--o{ SALES_ORDER : 下单
  SALES_ORDER ||--|{ SO_ITEM : 含
  SALES_ORDER ||--o{ DELIVERY : 发货
  DELIVERY ||--|{ DELIVERY_ITEM : 含
  SO_ITEM ||--o{ DELIVERY_ITEM : 出库
  BATCH ||--o{ SO_ITEM : 指定批次
  SALES_ORDER ||--o{ SALES_RETURN : 退货
  SO_ITEM ||--o{ SALES_RETURN : 关联
  SALES_RETURN ||--o| RETURN_INSPECTION : 待检
  BATCH ||--o{ RECALL : 召回
  RECALL ||--|{ RECALL_NOTICE : 通知
  CUSTOMER ||--o{ RECALL_NOTICE : 受通知
  RECALL ||--o{ RECALL_RETURN : 客户退回
  RECALL ||--o{ RECALL_DISPOSAL : 处置
  SALES_ORDER ||--o{ RECEIVABLE : 形成应收
  RECEIVABLE ||--o{ RECEIPT : 收款
```

## 3. 分域实体说明

### 3.1 主数据域

| 实体 | 说明 | 关键属性 |
| --- | --- | --- |
| SUPPLIER 供应商 | 药品来源单位 | 编码、名称、联系人、电话、状态 |
| CUSTOMER 客户 | 机构客户 | 编码、名称、联系人、电话、结算方式、状态 |
| DRUG 药品 | 品种级主数据 | 编码、通用名、商品名、规格、剂型、生产企业、基本单位、储存条件、状态 |
| DRUG_PACK 包装规格 | 包装单位与换算 | 药品、包装单位、换算系数、是否采购默认 |
| WAREHOUSE 仓库 | 存储主体 | 编码、名称、类型 |
| LOCATION 库位 | 库存最小存放位置 | 所属仓库、库位码、名称 |
| SYS_USER 用户 | 操作人 | 账号、密码散列、姓名、角色码、状态 |
| SYS_CONFIG 配置 | 业务参数 | 键、值、说明（临期天数、有效期规则、编号前缀） |

联系：供应商 1:N 批次；药品 1:N 包装规格；药品 1:N 批次；仓库 1:N 库位。

### 3.2 采购入库域

| 实体 | 说明 | 关键属性 |
| --- | --- | --- |
| PURCHASE_ORDER 采购订单 | 采购单头 | 单号、供应商、状态、总金额、制单人、时间 |
| PO_ITEM 采购明细 | 药品与数量 | 药品、采购数量、包装单位、系数、单价、金额、已到货量 |
| ARRIVAL 到货登记 | 一次到货 | 到货单号、关联采购单、到货时间、状态 |
| INBOUND 验收入库单 | 仓库验收 | 入库单号、关联到货、仓库、状态、确认时间 |
| INBOUND_ITEM 入库明细 | 批次级入库 | 关联采购明细、批次、库位、数量、进价、有效期、质检结果 |
| BATCH 批次 | 追溯单元 | 药品、批号、生产日期、有效期、供应商、进价、质量状态 |

联系：采购单 1:N 明细；采购单 1:N 到货；到货 1:1 入库单（可拆多张，取 1:N 更宽松，实现按 1:N）；入库明细 N:1 批次（同批号复用批次）。

### 3.3 库存域

| 实体 | 说明 | 关键属性 |
| --- | --- | --- |
| INVENTORY 批次库存 | 批次 × 库位余额 | 批次、库位、账面量、可售量、冻结量、版本号 |
| STOCK_LEDGER 库存流水 | 不可变台账 | 流水号、业务类型、业务单号、批次、库位、变动量、变动后余额、单位成本、操作人、幂等键 |
| STOCK_ADJUST 盘点调整 | 差异调整单 | 调整单号、批次、库位、调整量、原因、审核人 |

约束联系：`INVENTORY(批次, 库位)` 唯一；每次变动必须产生一条 `STOCK_LEDGER`，且 `变动量合计 = 账面量`。

### 3.4 销售退货域

| 实体 | 说明 | 关键属性 |
| --- | --- | --- |
| SALES_ORDER 销售订单 | 销售单头 | 单号、客户、状态、总金额、制单人 |
| SO_ITEM 销售明细 | 指定批次 | 药品、批次、库位、数量、售价、已发货量、已退量 |
| DELIVERY 出库单 | 一次发货 | 出库单号、销售单、状态、发货时间、操作人 |
| DELIVERY_ITEM 出库明细 | 实际拣货 | 出库单、销售明细、批次、库位、数量、成本快照 |
| SALES_RETURN 销售退货 | 退货单头+明细合一（按明细行建单） | 退货单号、销售单、销售明细、客户、批次、数量、原因、状态 |
| RETURN_INSPECTION 退货质检 | 质检结论 | 退货单、质检人、结果、结论说明、时间 |

联系：销售单 1:N 明细；销售单 1:N 出库单；出库明细 N:1 销售明细；退货 N:1 销售明细与批次；退货 1:1 质检（可多次复检取最近一次）。

### 3.5 召回与财务域

| 实体 | 说明 | 关键属性 |
| --- | --- | --- |
| RECALL 召回单 | 批次召回 | 召回单号、批次、原因、级别、发起人、状态、关闭时间 |
| RECALL_NOTICE 召回通知 | 对客户的告知 | 召回单、客户、应通知量、通知时间、确认状态 |
| RECALL_RETURN 召回退回 | 客户退回登记 | 召回单、客户、退回量、入库库位、时间、处置状态 |
| RECALL_DISPOSAL 召回处置 | 处置结果 | 召回单、处置方式、数量、执行人、时间 |
| RECEIVABLE 应收 | 应收单 | 客户、来源单据、应收金额、已收金额、状态 |
| RECEIPT 收款 | 实收登记 | 应收单、金额、方式、时间、经办人 |

联系：批次 1:N 召回；召回 1:N 通知、1:N 退回、1:N 处置；销售单 1:N 应收；应收 1:N 收款。

### 3.6 审计域

| 实体 | 说明 |
| --- | --- |
| AUDIT_LOG 操作日志 | 用户、动作、对象类型/ID、详情、IP、时间 |
| PRICE_CHANGE_LOG 价格变更 | 药品、变更字段、旧值、新值、操作人、生效时间 |

## 4. 关键业务约束（概念层）

1. 批次来源唯一：一个批次只能对应一个供应商、一份采购入库来源，批号在同一药品下唯一。
2. 可售资格：批次 `status = NORMAL` 且未过期，方可进入可售池；`QUARANTINE / EXPIRED / RECALLED / DISPOSED` 一律冻结。
3. 数量守恒：`qty_on_hand = qty_available + qty_frozen`；`qty_available >= 0`。
4. 单据累计约束：到货累计 ≤ 采购量；发货累计 ≤ 销售量；退货累计 ≤ 发货量；召回退回累计 ≤ 该客户已购量。
5. 快照原则：单据行保存药品名称、规格、单位、系数、单价，主数据后续变更不影响历史。
6. 幂等原则：出库、退货、召回通知/退回/处置以"业务单号 + 明细 + 动作"唯一约束保证一次生效。

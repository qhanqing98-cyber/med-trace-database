# SQL 手写任务卡 · 总览

> 课程要求：数据库 SQL 语句必须本人手写。
> 因此约定：`db/` 是你的手写区，我只做讲解、验收与评审，不把成品 DDL 贴进 `db/`；
> 我此前生成的完整脚本已归档到本机 `_reference/`（已加入 .gitignore，不随仓库提交），仅作你写完后的对照。

## 1. 协作循环

```
我发任务卡（目标/约束/示例/自检题）
      ↓
你写 SQL 到 db/ 下对应文件
      ↓
我执行校验（建库、约束反例、对账、EXPLAIN）并给评审意见
      ↓
你按意见修改，自己 commit（提交信息写清本卡完成内容）
      ↓
进入下一张卡
```

规则：同一时间只推进一张卡；当前卡验收通过前不发下一张的完整提示，避免一次抄完。

## 2. 交付与验收方式

- 脚本位置：`db/01_xxx.sql`、`db/02_xxx.sql`……按卡编号，单文件可重复执行（先删后建）。
- 我执行的验收动作：
  1. 在测试库执行你的脚本，报告第一个报错与行号，并解释原因；
  2. 用"反例数据"验证约束是否真的拦得住（重复编码、负数量、超量累计、越权状态等）；
  3. 查询信息模式（`INFORMATION_SCHEMA`）核对主键、外键、唯一键、索引是否齐全；
  4. 对账：库存余额是否等于流水合计，单据金额是否等于明细合计；
  5. `EXPLAIN` 检查高频查询是否走索引。
- 你需要自检：每张卡末尾的 2~3 个问题，答案写在卡片末尾的"我的回答"里（答辩直接用）。

## 3. 卡片清单（按依赖顺序）

| 编号 | 卡片 | 主要对象 | 状态 |
| --- | --- | --- | --- |
| T01 | 建库与用户配置 | sys_user、sys_config | 已验收 |
| T02 | 主数据 | supplier、customer、drug、drug_pack、warehouse、location | 已验收 |
| T03 | 批次 | batch | 已验收 |
| T04 | 采购 | purchase_order、purchase_order_item | 已发放 |
| T05 | 到货与验收入库 | arrival、inbound、inbound_item | 进行中 |
| T06 | 库存与流水 | inventory、stock_ledger、stock_adjust | 待发放 |
| T07 | 销售与出库 | sales_order、sales_order_item、delivery、delivery_item | 待发放 |
| T08 | 退货 | sales_return、return_inspection | 待发放 |
| T09 | 召回 | recall、recall_notice、recall_return、recall_disposal | 待发放 |
| T10 | 财务与审计 | receivable、receipt、audit_log、price_change_log | 待发放 |
| T11 | 视图 | 批次库存、临期、药品库存、应收 | 待发放 |
| T12 | 存储过程与关键查询 | 过期冻结、FEFO 候选、收发存、追溯 | 待发放 |
| T13 | 模拟数据 | 各表演示数据（可选，最后做） | 待发放 |

## 4. 提交规范

- 每完成一张卡提交一次：`feat(db): 完成 T01 用户与配置表`
- 提交信息只写你实际做的内容；不要把我给出的评审意见原样搬运成自己的话。
- 不提交 `_reference/`、`.env`、数据库导出。

## 5. 复习锚点

每张卡都会用到这三件事，写不出来时先回到这里：

1. **类型**：整数 `BIGINT`、金额 `DECIMAL(14,2)`、单价 `DECIMAL(14,4)`、数量 `DECIMAL(14,3)`、日期 `DATE`、时间 `DATETIME`、状态用 `VARCHAR(20)` + `CHECK`。
2. **约束**：主键 `PRIMARY KEY`、外键 `FOREIGN KEY`、唯一 `UNIQUE KEY`、范围 `CHECK`、默认值 `DEFAULT`。
3. **索引**：外键列、经常出现在 `WHERE`/`ORDER BY` 的列要建索引；组合索引把选择性高的列放前面。

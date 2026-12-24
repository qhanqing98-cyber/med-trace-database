# 04 系统总体设计

## 1. 总体架构

```mermaid
flowchart LR
  subgraph Browser[浏览器]
    SPA[Vue3 SPA<br/>Element Plus]
  end
  subgraph Server[应用服务器]
    API[FastAPI<br/>路由/鉴权/校验]
    SVC[Service 层<br/>业务规则/事务]
    REPO[Repository 层<br/>SQLAlchemy]
  end
  DB[(MySQL 8.4<br/>InnoDB)]
  SPA -->|HTTP/JSON + JWT| API --> SVC --> REPO --> DB
```

B/S 三层：表现层（Vue3）、应用层（FastAPI 分层）、数据层（MySQL）。前后端通过 REST/JSON 交互，JWT 承载身份与角色。

## 2. 后端分层与目录

```
backend/app/
  main.py                 # 装配路由、CORS、异常处理、启动自检
  core/config.py          # 读取 .env：数据库、JWT、临期阈值
  core/security.py        # 密码校验、JWT 签发/解析、角色依赖
  core/response.py        # 统一响应体与分页结构
  core/exceptions.py      # 业务异常与全局异常处理
  core/deps.py            # 会话、当前用户依赖
  api/v1/auth.py          # 登录、当前用户
  api/v1/masterdata.py    # 药品/包装/供应商/客户/仓库/库位
  api/v1/purchase.py      # 采购订单、到货
  api/v1/inbound.py       # 验收入库
  api/v1/inventory.py     # 库存查询、调整
  api/v1/sales.py         # 销售订单、候选批次、出库
  api/v1/returns.py       # 退货、质检
  api/v1/recall.py        # 召回、通知、退回、处置
  api/v1/finance.py       # 应收、收款
  api/v1/report.py        # 收发存、购销、追溯、质量看板
  services/*.py           # 每个业务域一个服务，持有事务边界
  repositories/*.py       # 查询封装：分页、批量预取、行锁
  models/*.py             # ORM 映射，与 schema.sql 一一对应
  schemas/*.py            # Pydantic 出入参，禁止直接暴露 ORM
```

规则：路由 ≤ 30 行（校验 + 调服务 + 组装响应）；服务不写 SQL；仓储不做业务判断。

## 3. 前端结构

```
frontend/src/
  api/            # 按域拆分的 axios 封装，统一错误提示
  views/          # 登录、采购、入库、库存、销售、退货、召回、报表
  components/     # 批次选择器、临期标签、金额/数量展示、单据状态标签
  router/         # 按角色过滤菜单，路由懒加载
  stores/         # 用户与字典缓存（药品/仓库等低频变更加缓存）
  styles/         # 全局样式与主题变量
```

## 4. 接口规划（REST，前缀 `/api/v1`）

| 域 | 方法与路径 | 说明 |
| --- | --- | --- |
| 认证 | `POST /auth/login`、`GET /auth/me` | 登录、当前用户 |
| 主数据 | `GET/POST/PUT /drugs`、`/suppliers`、`/customers`、`/warehouses`、`/locations` | 分页查询与维护 |
| 采购 | `GET/POST /purchase-orders`、`POST /purchase-orders/{id}/submit`、`POST /purchase-orders/{id}/cancel` | 下单与状态流转 |
| 到货 | `POST /arrivals`、`GET /arrivals` | 登记到货 |
| 入库 | `POST /inbounds`、`POST /inbounds/{id}/confirm`、`GET /inbounds/{id}` | 验收与确认入库 |
| 库存 | `GET /inventory/batches`、`GET /inventory/available?drug_id=`、`POST /inventory/adjust` | 批次库存、可售候选、盘点 |
| 销售 | `GET/POST /sales-orders`、`GET /sales-orders/{id}/candidates`、`POST /sales-orders/{id}/deliver` | 下单、FEFO 候选、出库 |
| 退货 | `POST /returns`、`POST /returns/{id}/inspect`、`GET /returns?status=` | 退货、质检裁决 |
| 召回 | `POST /recalls`、`POST /recalls/{id}/notify`、`POST /recalls/{id}/returns`、`POST /recalls/{id}/dispose`、`POST /recalls/{id}/close` | 召回全流程 |
| 财务 | `GET /receivables`、`POST /receivables/{id}/receipts` | 应收与收款 |
| 报表 | `GET /reports/stock-flow`、`/reports/turnover`、`/reports/trace/batch/{id}`、`/reports/quality` | 收发存、购销、追溯、看板 |
| 配置 | `GET/PUT /configs`、`GET /audit-logs` | 参数与审计 |

## 5. 状态机

| 单据 | 状态迁移 |
| --- | --- |
| 采购订单 | `DRAFT → SUBMITTED → PARTIAL → RECEIVED → CLOSED`；`DRAFT/SUBMITTED → CANCELLED` |
| 到货 | `PENDING → INSPECTED`；`PENDING → CANCELLED` |
| 入库单 | `DRAFT → CONFIRMED`；`DRAFT → CANCELLED` |
| 销售订单 | `NEW → ALLOCATED → PARTIAL → SHIPPED → CLOSED`；`NEW/ALLOCATED → CANCELLED` |
| 退货 | `PENDING_QC → PASSED/REJECTED → CLOSED` |
| 召回 | `INITIATED → NOTIFYING → RETURNING → CLOSED`；`INITIATED → CANCELLED` |
| 批次 | `NORMAL → QUARANTINE/RECALLED/EXPIRED → DISPOSED`；`QUARANTINE → NORMAL`（质检放行） |

迁移合法性集中在服务层 `ALLOWED_TRANSITIONS` 表，非法迁移抛业务异常。

## 6. 并发与一致性方案

1. **防超卖**：出库事务内按 `(batch_id, location_id)` 升序对 `inventory` 行执行 `SELECT ... FOR UPDATE`，校验 `qty_available >= qty` 后扣减；升序加锁避免死锁。扣减失败整单回滚，返回可用量与批次信息。
2. **余额守恒**：`CHECK (qty_on_hand = qty_available + qty_frozen)` 与 `CHECK (qty_available >= 0)` 由数据库兜底。
3. **幂等**：`stock_ledger.idem_key`、`receivable(source_type, source_id)`、`recall_notice(recall_id, customer_id)`、`recall_disposal(return_id, method)`、`return_inspection(return_id)` 唯一约束兜底，重复请求捕获唯一冲突后返回首次结果。
4. **累计量校验**：到货、发货、退货在服务层以 `UPDATE ... WHERE 累计量 + 本次 <= 总量` 条件更新，影响行数为 0 即视为越界。
5. **事务粒度**：一个业务动作一个事务；外部调用（无）与文件操作不进入事务。
6. **对账**：定时任务（应用内 APScheduler 或手动接口）调用 `sp_expire_batches` 并校验 `Σ 流水 = 账面余额`，差异写入审计日志。

## 7. 性能设计

| 关注点 | 措施 |
| --- | --- |
| 列表查询 | 服务端分页（默认 20/上限 200），按主键或时间倒序游标可选；避免 `SELECT *` 大字段 |
| 索引 | 见 `03-logical.md` 第 3 节；所有外键显式索引，报表查询命中 `(batch_id, created_at)` 等组合索引 |
| N+1 | 明细批量 `IN` 预取，或 `JOIN` 一次取回；响应组装不在循环内查库 |
| 报表 | 使用 `v_batch_stock`、`v_drug_stock`、`v_receivable_status` 视图 + 单条聚合 SQL；区间查询按时间索引 |
| 缓存 | 药品/仓库/库位等低频字典在前端 Pinia 缓存，后端不做进程内缓存以保证多实例一致 |
| 前端 | 路由懒加载、表格虚拟滚动（大数据量页）、请求并发合并、避免重复提交 |
| 连接池 | SQLAlchemy `pool_size=10`、`pool_pre_ping=True`、`pool_recycle=1800` |

## 8. 安全设计

- 口令 bcrypt（cost 10）存储；登录失败不区分"用户不存在/口令错误"。
- JWT `HS256`，有效期 8 小时，密钥来自 `.env`，不入库不入 git。
- 接口按 `role_code` 鉴权；数据行级范围（本人/本仓库/本客户）在服务层过滤。
- 全部 SQL 参数化（ORM 或绑定变量）；禁止字符串拼接。
- 关键操作写 `audit_log`；导出与批量操作二次确认。

## 9. 统一响应与错误码

```json
{ "code": 0, "message": "ok", "data": {}, "trace_id": "..." }
```

| 业务码 | 含义 |
| --- | --- |
| 0 | 成功 |
| 1001 | 参数校验失败 |
| 1002 | 未登录 / 令牌失效 |
| 1003 | 无权限 |
| 2001 | 资源不存在 |
| 2002 | 状态不允许该操作 |
| 3001 | 可售数量不足 |
| 3002 | 累计数量越界（超收/超发/超退） |
| 3003 | 批次不可售（过期/待检/隔离/召回） |
| 3004 | 重复提交（幂等命中） |
| 4001 | 数据库约束冲突 |
| 5000 | 服务器内部错误 |

## 10. 实施阶段（每阶段完成即提交）

| 阶段 | 内容 | 验收要点 |
| --- | --- | --- |
| P0 设计基线 | 需求、ER、逻辑结构、schema、seed、本文件 | SQL 可在 MySQL 8.4 一次执行；数据可核对 |
| P1 骨架 | 工程结构、配置、会话、统一响应/异常、登录与 RBAC、前端登录与主框架 | 登录可用，越权被拒 |
| P2 主数据 | 药品/包装/供应商/客户/仓库库位 CRUD + 页面 | 分页、唯一校验 |
| P3 采购入库 | 采购单、到货、验收、批次与库位、入库流水 | 分次到货累计校验、不合格隔离 |
| P4 销售出库 | 订单、FEFO 候选、临期提示、行锁扣减、应收生成 | 并发压测不超卖 |
| P5 退货 | 退货登记、待检、质检放行/隔离 | 退货不直接加可售、累计校验 |
| P6 召回 | 冻结、通知、退回、处置、关闭 | 幂等、已售追溯 |
| P7 报表 | 收发存、购销金额、批次追溯、质量看板、应收实收 | 与流水对平 |
| P8 收尾 | 演示数据完善、测试、报告草稿 | 全流程演示脚本可复现 |

## 11. 运行与环境

```
# 数据库
mysql -uroot -p < db/schema.sql
mysql -uroot -p < db/seed.sql

# 后端
cd backend && python -m venv .venv && .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn app.main:app --reload

# 前端
cd frontend && npm install && npm run dev
```

配置项集中在 `backend/.env.example`：`DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME/JWT_SECRET/JWT_EXPIRE_MINUTES`。

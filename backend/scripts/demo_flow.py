"""全流程演示脚本：一条命令，把「采购 → 入库 → 销售 → 退货 → 召回 → 追溯与报表」跑通。

运行方式（在本仓库根目录）：
    cd backend
    $env:PYTHONPATH='.'; .\.venv\Scripts\python.exe scripts\demo_flow.py

设计要点：

1. **走真实 HTTP 接口，不用 dependency_overrides 偷懒**。
   演示验证的是"整套系统"，包括 JWT 登录、角色鉴权、中间件、统一响应体；
   如果直接注入假用户，登录与越权这两块就永远演示不到。

2. **每次运行都从演示基线出发，跑完原样还原**。
   脚本开头对"会被改动的表"做快照（各表最大 id + 库存行 + 批次状态 + 应收金额），
   finally 里按 id 倒序删除本次新增单据、恢复被改动的余额。
   这样脚本可以反复演示，也不会把 `db/13_seed.sql` 的基线弄脏。

3. **每一步都打印"应该看到什么"**。
   演示时数字与预期不符，说明业务规则被改坏了；脚本用断言把它变成明确失败，
   而不是打印一堆数字让观众自己判断。
"""

import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

# 允许在 backend 目录下直接运行：把 backend 根加入 sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import engine
from app.main import app

API = "/api/v1"
PASSWORD = "123456"
TODAY = date.today()

# 本次演示会被写入/改动的表：删除顺序必须"子表 → 父表"（外键约束决定）
_DOC_TABLES = [
    "recall_notice", "recall", "sales_return", "delivery_item", "delivery",
    "sales_order_item", "sales_order", "receipt", "receivable",
    "inbound_item", "inbound", "arrival", "purchase_order_item", "purchase_order",
]
# 流水与批次要等"新增库存行"删掉之后才能删（inventory 引用 batch）
_EXTRA_TABLES = ["stock_ledger", "batch"]


def d(value) -> Decimal:
    return Decimal(str(value))


def step(title: str) -> None:
    print(f"\n=== {title} ===")


def ok(resp, label: str):
    """断言业务成功并返回 data，失败时把完整响应打出来便于定位。"""
    body = resp.json()
    assert resp.status_code == 200 and body["code"] == 0, f"{label} 失败：{body}"
    return body["data"]


def expect(resp, code: int, label: str) -> dict:
    body = resp.json()
    assert body["code"] == code, f"{label} 期望 {code}，实际 {body}"
    print(f"  ✓ {label} → {code}：{body['message']}")
    return body


# ---------------------------------------------------------------------------
# 快照与恢复
# ---------------------------------------------------------------------------
def snapshot() -> dict:
    snap = {"max_id": {}, "inventory": [], "batch_status": [], "receivable": []}
    with engine.connect() as conn:
        for table in _DOC_TABLES + _EXTRA_TABLES:
            snap["max_id"][table] = int(
                conn.execute(text(f"SELECT COALESCE(MAX(id), 0) FROM {table}")).scalar()
            )
        snap["inventory"] = conn.execute(
            text(
                "SELECT batch_id, location_id, qty_on_hand, qty_available, qty_frozen, version "
                "FROM inventory"
            )
        ).all()
        snap["batch_status"] = conn.execute(text("SELECT id, status FROM batch")).all()
        snap["receivable"] = conn.execute(
            text("SELECT id, amount, received_amount, status FROM receivable")
        ).all()
    return snap


def restore(snap: dict) -> None:
    with engine.begin() as conn:
        # 按"子表 → 父表"顺序删除本次新增的单据与流水
        for table in _DOC_TABLES:
            conn.execute(
                text(f"DELETE FROM {table} WHERE id > :max_id"),
                {"max_id": snap["max_id"][table]},
            )
        # 恢复库存：先删演示新增的 (批次,库位) 行，再把原有行写回快照值
        keep = {(row[0], row[1]) for row in snap["inventory"]}
        for batch_id, location_id in conn.execute(
            text("SELECT batch_id, location_id FROM inventory")
        ).all():
            if (batch_id, location_id) not in keep:
                conn.execute(
                    text("DELETE FROM inventory WHERE batch_id=:b AND location_id=:l"),
                    {"b": batch_id, "l": location_id},
                )
        for row in snap["inventory"]:
            conn.execute(
                text(
                    "UPDATE inventory SET qty_on_hand=:oh, qty_available=:av, "
                    "qty_frozen=:fz, version=:v WHERE batch_id=:b AND location_id=:l"
                ),
                {
                    "oh": row[2], "av": row[3], "fz": row[4], "v": row[5],
                    "b": row[0], "l": row[1],
                },
            )
        # 新增库存行已清干净，才能删本次的流水与批次
        for table in _EXTRA_TABLES:
            conn.execute(
                text(f"DELETE FROM {table} WHERE id > :max_id"),
                {"max_id": snap["max_id"][table]},
            )
        for row in snap["batch_status"]:
            conn.execute(
                text("UPDATE batch SET status=:s WHERE id=:id"),
                {"s": row[1], "id": row[0]},
            )
        for row in snap["receivable"]:
            conn.execute(
                text(
                    "UPDATE receivable SET amount=:a, received_amount=:r, status=:s "
                    "WHERE id=:id"
                ),
                {"a": row[1], "r": row[2], "s": row[3], "id": row[0]},
            )
        # 本次生成过的单号序列一并清掉，保证下次演示单号从 1 开始
        conn.execute(text("DELETE FROM sys_config WHERE config_key LIKE 'seq:%'"))


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> None:
    snap = snapshot()
    print(f"已记录演示基线快照：{len(snap['inventory'])} 行库存、"
          f"{sum(1 for _ in snap['receivable'])} 张应收")
    failed = False
    try:
        with TestClient(app) as client:
            # ---------------------------------------------------------------
            step("1. 登录与鉴权：五个岗位各拿一个 Token")
            tokens = {}
            for username, role in (
                ("admin", "ADMIN"), ("caigou", "PURCHASER"), ("cangku", "WAREHOUSE"),
                ("xiaoshou", "SALES"), ("zhijian", "QA"),
            ):
                data = ok(
                    client.post(f"{API}/auth/login", json={"username": username, "password": PASSWORD}),
                    f"登录 {username}",
                )
                tokens[role] = {"Authorization": f"Bearer {data['access_token']}"}
                print(f"  ✓ {username:<9} → {data['user']['role_code']:<9} {data['user']['real_name']}")

            admin, buyer = tokens["ADMIN"], tokens["PURCHASER"]
            keeper, seller, qa = tokens["WAREHOUSE"], tokens["SALES"], tokens["QA"]

            # 越权示例：采购员不能建销售单
            expect(
                client.post(
                    f"{API}/sales-orders",
                    json={"customer_id": 1, "items": [{"drug_id": 1, "batch_id": 1, "qty": "1", "unit_price": "1"}]},
                    headers=buyer,
                ),
                1003,
                "采购员建销售单被拒",
            )

            # ---------------------------------------------------------------
            step("2. 主数据：确认药品、供应商、客户可用")
            drugs = ok(client.get(f"{API}/drugs", params={"page_size": 50}, headers=admin), "药品列表")
            suppliers = ok(
                client.get(f"{API}/suppliers", params={"page_size": 50}, headers=admin), "供应商列表"
            )
            customers = ok(
                client.get(f"{API}/customers", params={"page_size": 50}, headers=admin), "客户列表"
            )
            print(f"  ✓ 药品 {drugs['total']} 个、供应商 {suppliers['total']} 家、客户 {customers['total']} 家")
            drug = next(item for item in drugs["items"] if item["code"] == "D003")
            supplier = suppliers["items"][0]
            customer = customers["items"][2]  # 演示里换一个客户，避免和历史单据混在一起
            print(f"  ✓ 本次演示药品：{drug['generic_name']}（{drug['spec']}），供应商：{supplier['name']}，客户：{customer['name']}")

            # ---------------------------------------------------------------
            step("3. 采购：下单 → 提交（数量按包装单位录入，服务层折算基本单位）")
            po = ok(
                client.post(
                    f"{API}/purchase-orders",
                    json={
                        "supplier_id": supplier["id"],
                        "remark": "演示：质量追溯全流程",
                        "items": [
                            {"drug_id": drug["id"], "pack_unit": "盒", "qty": "60", "unit_price": "12.4500"}
                        ],
                    },
                    headers=buyer,
                ),
                "建采购单",
            )
            po_item_id = po["items"][0]["id"]
            print(f"  ✓ 采购单 {po['order_no']}，金额 {po['total_amount']}，状态 {po['status']}")
            po = ok(client.post(f"{API}/purchase-orders/{po['id']}/submit", headers=buyer), "提交采购单")
            assert po["status"] == "SUBMITTED"
            print(f"  ✓ 提交后状态 {po['status']}（此时还没有库存，要等到货验收）")

            # ---------------------------------------------------------------
            step("4. 到货与验收入库：新批次落库并写流水")
            arrival = ok(
                client.post(f"{API}/arrivals", json={"po_id": po["id"], "remark": "演示到货"}, headers=keeper),
                "登记到货",
            )
            inbound = ok(
                client.post(
                    f"{API}/inbounds",
                    json={
                        "arrival_id": arrival["id"],
                        "warehouse_id": 1,
                        "remark": "演示验收合格",
                        "items": [
                            {
                                "po_item_id": po_item_id,
                                "location_id": 1,
                                "qty": "60",
                                "qc_result": "PASS",
                                "batch_no": f"DEMO{TODAY:%Y%m%d}",
                                "production_date": str(TODAY - timedelta(days=100)),
                                "expiry_date": str(TODAY + timedelta(days=500)),
                            }
                        ],
                    },
                    headers=keeper,
                ),
                "建入库单",
            )
            print(f"  ✓ 入库单 {inbound['inbound_no']} 草稿已建（此时库存仍为 0）")
            inbound = ok(client.post(f"{API}/inbounds/{inbound['id']}/confirm", headers=keeper), "确认入库")
            batch_id = inbound["items"][0]["batch_id"]
            assert inbound["status"] == "CONFIRMED"
            print(f"  ✓ 确认入库：批次 id={batch_id}，库位 1 增加 60，流水 PURCHASE_IN +60")

            stock = ok(
                client.get(f"{API}/inventory/batches", params={"batch_id": batch_id}, headers=keeper),
                "批次库存",
            )
            row = stock["items"][0]
            assert d(row["qty_available"]) == d("60")
            print(f"  ✓ 台账核对：账面 {row['qty_on_hand']}，可售 {row['qty_available']}，冻结 {row['qty_frozen']}")

            # ---------------------------------------------------------------
            step("5. 销售：FEFO 候选 → 下单 → 提交占量 → 出库（扣库存、生成应收）")
            candidates = ok(
                client.get(f"{API}/sales-orders/candidates", params={"drug_id": drug["id"]}, headers=seller),
                "FEFO 候选",
            )
            candidate = next(c for c in candidates["items"] if c["batch_id"] == batch_id)
            print(f"  ✓ 候选批次 {candidate['batch_no']}：可售 {candidate['qty_available']}，"
                  f"已分配 {candidate['qty_allocated']}，可承诺 {candidate['qty_sellable']}，"
                  f"剩余 {candidate['days_to_expiry']} 天（临期={candidate['is_expiring']}）")

            so = ok(
                client.post(
                    f"{API}/sales-orders",
                    json={
                        "customer_id": customer["id"],
                        "remark": "演示销售",
                        "items": [
                            {"drug_id": drug["id"], "batch_id": batch_id, "qty": "20", "unit_price": "15.8000"}
                        ],
                    },
                    headers=seller,
                ),
                "建销售单",
            )
            so_item_id = so["items"][0]["id"]
            print(f"  ✓ 销售单 {so['order_no']}，金额 {so['total_amount']}，状态 {so['status']}（草稿不占量）")
            so = ok(client.post(f"{API}/sales-orders/{so['id']}/submit", headers=seller), "提交销售单")
            assert so["status"] == "ALLOCATED"
            print(f"  ✓ 提交后状态 {so['status']}：数量已占，但库存未扣（出库才扣）")

            delivery = ok(
                client.post(
                    f"{API}/sales-orders/{so['id']}/deliver",
                    json={"remark": "演示出库", "items": [{"so_item_id": so_item_id, "location_id": 1, "qty": "20"}]},
                    headers=keeper,
                ),
                "确认出库",
            )
            print(f"  ✓ 出库单 {delivery['delivery_no']} 已确认：库存 −20，流水 SALE_OUT −20，状态 {delivery['status']}")

            receivables = ok(
                client.get(f"{API}/receivables", params={"page_size": 50}, headers=admin),
                "应收列表",
            )
            ar = max(receivables["items"], key=lambda r: r["id"])
            assert d(ar["amount"]) == d("316.00")
            print(f"  ✓ 自动生成应收 {ar['receivable_no']}：金额 {ar['amount']}（20 × 15.80）")

            # ---------------------------------------------------------------
            step("6. 退货：登记 → 质检放行（只进退待检，不放行不加可售）")
            ret = ok(
                client.post(
                    f"{API}/returns",
                    json={"so_item_id": so_item_id, "qty": "5", "reason": "客户反馈外箱轻微破损，内包装完好"},
                    headers=seller,
                ),
                "登记退货",
            )
            print(f"  ✓ 退货单 {ret['return_no']}，数量 {ret['qty']}，状态 {ret['status']}（待检，进冻结）")
            ret = ok(
                client.post(
                    f"{API}/returns/{ret['id']}/inspect",
                    json={"qc_result": "PASS", "qc_conclusion": "外观完好，剩余效期充足，可回可售"},
                    headers=qa,
                ),
                "质检放行",
            )
            print(f"  ✓ 质检通过：5 件从冻结转入可售，状态 {ret['status']}；同时冲减应收")

            stock = ok(
                client.get(f"{API}/inventory/batches", params={"batch_id": batch_id}, headers=keeper),
                "批次库存",
            )
            row = stock["items"][0]
            assert d(row["qty_available"]) == d("45")
            print(f"  ✓ 台账核对：账面 {row['qty_on_hand']}，可售 {row['qty_available']}（60−20+5）")

            # ---------------------------------------------------------------
            step("7. 召回：冻结 → 通知 → 退回隔离 → 销毁处置 → 关闭")
            recall = ok(
                client.post(
                    f"{API}/recalls",
                    json={"batch_id": batch_id, "reason": "留样稳定性考察含量下降，低于内控标准", "level": "LEVEL3"},
                    headers=qa,
                ),
                "发起召回",
            )
            print(f"  ✓ 召回单 {recall['recall_no']}：批次立即全局禁售（状态 {recall['status']}）")

            stock = ok(
                client.get(f"{API}/inventory/batches", params={"batch_id": batch_id}, headers=keeper),
                "批次库存",
            )
            assert all(d(r["qty_available"]) == 0 for r in stock["items"])
            print(f"  ✓ 冻结核对：{len(stock['items'])} 个库位可售全部为 0，冻结合计 "
                  f"{sum(d(r['qty_frozen']) for r in stock['items'])}")

            recall = ok(client.post(f"{API}/recalls/{recall['id']}/notify", headers=qa), "通知客户")
            notice = next(n for n in recall["notices"] if n["customer_id"] == customer["id"])
            assert d(notice["notified_qty"]) == d("20")
            print(f"  ✓ 已售追溯：通知 {len(recall['notices'])} 个客户，本次客户应退上限 "
                  f"{notice['notified_qty']}（= 该客户该批次已购量）")

            recall = ok(
                client.post(
                    f"{API}/recalls/{recall['id']}/returns",
                    json={"customer_id": customer["id"], "qty": "5", "remark": "客户已退回 5 件"},
                    headers=keeper,
                ),
                "登记退回",
            )
            notice = next(n for n in recall["notices"] if n["customer_id"] == customer["id"])
            print(f"  ✓ 退回 {notice['returned_qty']} 件：进隔离库位冻结，状态 {recall['status']}")

            recall = ok(
                client.post(
                    f"{API}/recalls/{recall['id']}/dispose",
                    json={"customer_id": customer["id"], "method": "DESTROY", "qty": "5", "remark": "监督销毁"},
                    headers=qa,
                ),
                "销毁处置",
            )
            notice = next(n for n in recall["notices"] if n["customer_id"] == customer["id"])
            print(f"  ✓ 处置 {notice['disposed_qty']} 件（{notice['dispose_method']}）：账面与冻结同步减少")

            recall = ok(client.post(f"{API}/recalls/{recall['id']}/close", headers=qa), "关闭召回")
            assert recall["status"] == "CLOSED"
            print(f"  ✓ 召回关闭：状态 {recall['status']}，closed_at 已写入")

            # ---------------------------------------------------------------
            step("8. 追溯与报表：一条链路查到底，报表与流水对平")
            trace = ok(client.get(f"{API}/reports/trace/batch/{batch_id}", headers=admin), "批次追溯")
            stages = [event["stage"] for event in trace["events"]]
            print(f"  ✓ 批次 {trace['batch']['batch_no']}：状态 {trace['batch']['batch_status']}")
            for event in trace["events"]:
                print(f"      {event['occurred_at']}  {event['stage']}  {event['doc_no']:<20} "
                      f"{event['party'] or '':<14} {event['qty'] or '':>8}  {event['status']}")

            flow = ok(
                client.get(
                    f"{API}/reports/stock-flow",
                    params={"date_from": str(TODAY - timedelta(days=200)), "drug_id": drug["id"]},
                    headers=admin,
                ),
                "收发存",
            )
            line = flow["items"][0]
            print(f"  ✓ 收发存（{drug['code']}）：期初 {line['opening_qty']} + 入 {line['in_qty']} "
                  f"− 出 {line['out_qty']} + 调 {line['adjust_qty']} = 期末 {line['closing_qty']}")

            quality = ok(client.get(f"{API}/reports/quality", headers=admin), "质量看板")
            print(f"  ✓ 质量看板：临期 {quality['summary']['expiring_cnt']}、过期 "
                  f"{quality['summary']['expired_cnt']}、冻结 {quality['summary']['frozen_cnt']}、"
                  f"召回中 {quality['summary']['active_recall_cnt']}、对账差异 "
                  f"{quality['summary']['ledger_mismatch_cnt']}（必须为 0）")
            assert quality["summary"]["ledger_mismatch_cnt"] == 0

            # ---------------------------------------------------------------
            step("9. 总对账：报表期末合计 = 库存账面合计；每行库存 = 流水净额")
            flow = ok(
                client.get(
                    f"{API}/reports/stock-flow",
                    params={"date_from": str(TODAY - timedelta(days=200))},
                    headers=admin,
                ),
                "收发存合计",
            )
            with engine.connect() as conn:
                on_hand = d(conn.execute(text("SELECT COALESCE(SUM(qty_on_hand),0) FROM inventory")).scalar())
                mismatch = conn.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM (
                            SELECT v.id FROM inventory v
                            LEFT JOIN stock_ledger l
                                   ON l.batch_id = v.batch_id AND l.location_id = v.location_id
                            GROUP BY v.id, v.qty_on_hand
                            HAVING v.qty_on_hand <> COALESCE(SUM(l.change_qty * l.direction), 0)
                        ) t
                        """
                    )
                ).scalar()
            assert d(flow["totals"]["closing_qty"]) == on_hand, (flow["totals"], on_hand)
            assert mismatch == 0, f"库存与流水有 {mismatch} 行不平"
            print(f"  ✓ 报表期末合计 {flow['totals']['closing_qty']} = 库存账面 {on_hand}")
            print(f"  ✓ 库存 × 流水逐行对平：差异行 {mismatch}（应为 0）")

            print("\n全流程演示通过：采购 → 入库 → 销售 → 退货 → 召回 → 追溯与报表，全部闭环。")
    except AssertionError as exc:
        failed = True
        print(f"\n演示中断：{exc}")
        raise
    finally:
        restore(snap)
        print("已恢复到演示基线（可重复运行）。")


if __name__ == "__main__":
    main()
    sys.exit(0)

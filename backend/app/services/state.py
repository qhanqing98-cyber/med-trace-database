"""单据状态机：所有合法迁移集中在这一张表里。

为什么必须集中？
"谁能变成谁"是业务流程的骨架（设计文档 04 第 5 节）。如果允许在路由或服务里
随手 `order.status = "SUBMITTED"`，结果一定是：
- 某些入口漏判，已取消的单还能被提交；
- 同一个动作在不同接口里的判定不一致；
- 半年后没人说得清"到底哪些状态能到哪些状态"。
把迁移写成数据（字典），判断写成函数，流程就只有一个真相。

为什么用 frozenset 而不是 list？
迁移目标是集合语义（"允许去这些状态"），并且常量不该被运行时改掉。
"""

from app.core.exceptions import BizError
from app.core.response import BizCode

# 单据类型码：调用方传常量，避免各处写字符串写错
PURCHASE_ORDER = "PURCHASE_ORDER"
ARRIVAL = "ARRIVAL"
INBOUND = "INBOUND"
SALES_ORDER = "SALES_ORDER"
DELIVERY = "DELIVERY"
SALES_RETURN = "SALES_RETURN"
RECALL = "RECALL"

# 键：单据类型 → 当前状态 → 允许迁移到的状态集合
# 与 docs/design/04-system-design.md 第 5 节的状态机严格对应
ALLOWED_TRANSITIONS: dict[str, dict[str, frozenset[str]]] = {
    # 采购单：草稿 → 已提交 → 部分到货 → 全部到货 → 关闭；草稿/已提交可取消
    PURCHASE_ORDER: {
        "DRAFT": frozenset({"SUBMITTED", "CANCELLED"}),
        "SUBMITTED": frozenset({"PARTIAL", "RECEIVED", "CANCELLED"}),
        "PARTIAL": frozenset({"RECEIVED", "CLOSED"}),
        "RECEIVED": frozenset({"CLOSED"}),
        "CLOSED": frozenset(),
        "CANCELLED": frozenset(),
    },
    # 到货：待到货 → 已验收；待到货可取消（登记错了）
    ARRIVAL: {
        "PENDING": frozenset({"INSPECTED", "CANCELLED"}),
        "INSPECTED": frozenset(),
        "CANCELLED": frozenset(),
    },
    # 入库：草稿 → 已确认（确认才动库存）；草稿可作废
    INBOUND: {
        "DRAFT": frozenset({"CONFIRMED", "CANCELLED"}),
        "CONFIRMED": frozenset(),
        "CANCELLED": frozenset(),
    },
    # 销售单：新建 → 已分配（提交时校验并占量）→ 部分发货 → 全部发货 → 关闭
    # 注意 ALLOCATED 可以直达 SHIPPED：一次发完不必先经过 PARTIAL。
    # 取消只允许在"还没发过货"的两个状态：一旦发过货再取消，
    # 已出库的货就失去了销售依据，追溯链断掉（只能走退货）。
    SALES_ORDER: {
        "NEW": frozenset({"ALLOCATED", "CANCELLED"}),
        "ALLOCATED": frozenset({"PARTIAL", "SHIPPED", "CANCELLED"}),
        "PARTIAL": frozenset({"SHIPPED"}),
        "SHIPPED": frozenset({"CLOSED"}),
        "CLOSED": frozenset(),
        "CANCELLED": frozenset(),
    },
    # 出库：草稿 → 已确认（确认才扣库存、生成应收）；草稿可作废
    DELIVERY: {
        "DRAFT": frozenset({"CONFIRMED", "CANCELLED"}),
        "CONFIRMED": frozenset(),
        "CANCELLED": frozenset(),
    },
    # 退货：待检 → 合格/不合格（质检裁决）→ 已结案。
    # 裁决与结案在同一次请求里完成，但状态迁移仍分两步校验：
    # 先 PENDING_QC→PASSED/REJECTED，再 →CLOSED。
    # 这样"能不能从待检直接结案"由状态机说了算（不能），
    # 而不是靠服务层随手赋值。
    SALES_RETURN: {
        "PENDING_QC": frozenset({"PASSED", "REJECTED"}),
        "PASSED": frozenset({"CLOSED"}),
        "REJECTED": frozenset({"CLOSED"}),
        "CLOSED": frozenset(),
    },
    # 召回：已发起 → 通知中 → 退回中 → 已关闭；已发起可取消。
    # 两处放宽都在业务上站得住：
    # - NOTIFYING → CLOSED：该批次从未卖出，没有客户需要退回，通知完即可结案；
    # - 取消只允许 INITIATED：还没通知任何人，撤销冻结不会造成"客户白退一趟"。
    RECALL: {
        "INITIATED": frozenset({"NOTIFYING", "CANCELLED"}),
        "NOTIFYING": frozenset({"RETURNING", "CLOSED"}),
        "RETURNING": frozenset({"CLOSED"}),
        "CLOSED": frozenset(),
        "CANCELLED": frozenset(),
    },
}

_DOC_LABELS = {
    PURCHASE_ORDER: "采购单",
    ARRIVAL: "到货单",
    INBOUND: "入库单",
    SALES_ORDER: "销售单",
    DELIVERY: "出库单",
    SALES_RETURN: "退货单",
    RECALL: "召回单",
}


def ensure_transition(doc: str, current: str, target: str) -> None:
    """校验一次状态迁移是否合法，非法直接抛 2002。

    只做判断、不改状态：真正的赋值留在调用它的服务方法里，
    这样"判断"与"落库"都在同一个事务、同一个函数里，读代码时一眼能对上。
    """
    allowed = ALLOWED_TRANSITIONS.get(doc, {}).get(current, frozenset())
    label = _DOC_LABELS.get(doc, doc)

    # 目标状态 = 当前状态：典型场景是用户连点两次"提交/确认"。
    # 这不是"状态不允许"，而是"已经做过了"，所以用 3004（幂等命中）：
    # 前端据此静默刷新即可，不必弹红色错误提示。
    if target == current:
        raise BizError(BizCode.DUPLICATE_SUBMIT, f"{label}已经是 {current} 状态，请勿重复操作")

    if target not in allowed:
        # 提示里同时给出"现在是什么"和"允许去哪"，前端可以直接展示
        allowed_text = "、".join(sorted(allowed)) or "无"
        raise BizError(
            BizCode.STATE_NOT_ALLOWED,
            f"{label}当前状态 {current} 不能变更为 {target}（允许：{allowed_text}）",
        )

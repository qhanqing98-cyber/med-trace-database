"""单据编号生成器：前缀 + 日期 + 当日流水号，例如 PO202612250001。

为什么单号必须由服务端生成？
前端自己拼单号 = 谁都能造号，重复、跳号、格式不统一都无从约束；
而单号是以后追查一张单据的入口，必须由同一个地方保证唯一与可读。

为什么不用"当天最大单号 + 1"？
两个请求同时读到最大号 0007，都会生成 0008，唯一键必然抛 1062。
"先读后写"的序号天生存在并发窗口，靠重试补不干净。

这里的做法：把"当日流水号"寄存在 sys_config，借它的唯一键 config_key
当一行计数器：
    INSERT ... ON DUPLICATE KEY UPDATE config_value = config_value + 1
这一条语句会对计数器行加**排他行锁**，锁一直持有到事务提交。
第二个请求被挡在行锁上，等第一个提交后才拿到 2。
于是"取号"和"用号写单据"天然串行：不重号、不跳号、不依赖重试。

三点代价，必须知道：
1. 计数行和单据在同一个事务里，回滚时号也一起回滚——号会被下次复用，
   但绝不会出现两张单同号；
2. sys_config 里会出现 `seq:PO:20261225` 这类键，以后做配置管理接口时
   必须按 `seq:` 前缀过滤掉：它们是系统内部数据，不是业务参数；
3. 日期取应用服务器的本地日期，与库存流水等 DATETIME 的口径保持一致。

调用约束：**必须在写事务里调用**（如 `with transaction(db):` 内）。
在事务外调用会各自提交，计数器与单据就不再原子了。
"""

from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

# 各类单据的编号前缀。集中声明，避免在 6 个服务里各写一遍字符串写错
PURCHASE_ORDER = "PO"  # 采购订单
ARRIVAL = "AR"  # 到货登记
INBOUND = "IN"  # 验收入库单
STOCK_LEDGER = "LG"  # 库存流水
SALES_ORDER = "SO"  # 销售订单
DELIVERY = "DL"  # 出库单
# 应收：DDL 演示数据里写的是 AR20260101，但 AR 已经给到货单用了。
# 取号是按前缀分行的（seq:AR:yyyymmdd / seq:RE:yyyymmdd），同前缀混两种单
# 会让流水号互相顶掉，所以这里改用 RE，语义是 Receivable。
RECEIVABLE = "RE"  # 应收账款
RECEIPT = "RC"  # 收款单
SALES_RETURN = "SR"  # 销售退货单
RECALL = "RCL"  # 批次召回单

# 计数器键：一个前缀 + 一天一个计数器，跨天自动从 1 重新开始
_SEQ_KEY = "seq:{prefix}:{ymd}"

# 取号：第一次 INSERT 建行（值为 1）；以后每次命中唯一键就自增。
# CAST(... AS UNSIGNED) 是因为 config_value 是 VARCHAR —— 不转类型的话
# MySQL 的 '+' 会做字符串拼接风险（实际会隐式转换，但显式写更稳）。
_TAKE_SEQ = text(
    """
    INSERT INTO sys_config (config_key, config_value, remark)
    VALUES (:key, '1', :remark)
    ON DUPLICATE KEY UPDATE config_value = CAST(config_value AS UNSIGNED) + 1
    """
)

# 读回本次的值：同一事务内能读到刚写的行（幻读/可见性由 InnoDB 保证）
_READ_SEQ = text("SELECT config_value FROM sys_config WHERE config_key = :key")


def next_doc_no(db: Session, prefix: str, *, day: date | None = None) -> str:
    """取下一个单据号。返回形如 `PO202612250001`。

    day 可显式传入，用于补录历史单据或测试跨天行为；不传取今天。
    """
    day = day or date.today()
    ymd = day.strftime("%Y%m%d")
    key = _SEQ_KEY.format(prefix=prefix, ymd=ymd)

    db.execute(
        _TAKE_SEQ,
        {"key": key, "remark": f"{prefix} 单据每日流水号（系统自动维护，勿手工修改）"},
    )
    seq = int(db.scalar(_READ_SEQ, {"key": key}))
    # 4 位左补零：PO202612250001。一天超过 9999 张时会自然变 5 位（10000），
    # 不会截断也不会重号，只是位数变长。
    return f"{prefix}{ymd}{seq:04d}"

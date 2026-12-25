"""时间入参的统一口径：转成本地时间、去掉时区。

为什么需要这一个小函数（而不是在三个服务里各抄一遍）？
MySQL 的 DATETIME 不存时区，而前端很容易传来带时区的字符串
（例如 "2026-12-25T02:00:00Z"）。把带时区的 datetime 直接交给驱动，
SQLAlchemy 会拼出带 "+00:00" 后缀的字面量，MySQL 直接报 1292。

所以所有"可回填的历史时间"（到货时间、发货时间、到账时间）都走这里，
口径只有一个：本地时间 + 无时区；不传就用当前时间。
"""

from datetime import datetime


def local_naive(value: datetime | None) -> datetime:
    """把入参时间统一成"本地时间 + 无时区"。"""
    if value is None:
        return datetime.now()
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value

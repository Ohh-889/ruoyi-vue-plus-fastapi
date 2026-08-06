"""与 RuoYi 前端契约一致的基础序列化规则。"""

from __future__ import annotations

from datetime import UTC, datetime

_MAX_SAFE_INTEGER = 9_007_199_254_740_991


def serialize_long(value: int | None) -> int | str | None:
    """安全范围内保留数字，超出 JavaScript 安全范围时返回字符串。"""
    if value is None:
        return None
    if -_MAX_SAFE_INTEGER < value < _MAX_SAFE_INTEGER:
        return value
    return str(value)


def format_datetime(value: datetime | None) -> str | None:
    """按 RuoYi 全局 Jackson 配置输出日期时间。"""
    if value is None:
        return None
    return value.strftime("%Y-%m-%d %H:%M:%S")


def to_database_time(value: datetime | None) -> datetime | None:
    """把查询条件里的时间归一成库里存的那种：UTC，不带时区。

    审计列是 MySQL 的 DATETIME，存的是 UTC 但不记时区。带时区的入参不换算就直接按字面值
    比较，筛出来的区间会整体偏移几个小时，而且没有任何地方报错。
    """
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)

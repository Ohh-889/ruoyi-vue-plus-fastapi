"""与 RuoYi 前端契约一致的基础序列化规则。"""

from __future__ import annotations

from datetime import datetime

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

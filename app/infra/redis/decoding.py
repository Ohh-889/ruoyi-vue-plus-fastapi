"""redis 读命令返回值的类型收窄。

客户端一律开着 decode_responses（`REDIS_DECODE_RESPONSES`，默认 true），读回来的就是 str。
redis-py 的注解不看这个配置，一律给 bytes | str，于是每个仓储都要在自己那行解释一遍为什么
当 str 用是安全的。

这里只做类型收窄，不做解码：把那个开关关掉的话，坏的不是这两个函数，是下游拿它去
fromisoformat、去比较字符串的地方。
"""

from __future__ import annotations

from typing import Any, cast


def as_str(value: Any) -> str | None:
    """单个值的读命令（GET、GETDEL、带 GET 的 SET）。key 不存在时是 None。"""
    return cast("str | None", value)


def as_str_list(values: Any) -> list[str]:
    """一次返回一组成员的读命令（ZRANGE、SMEMBERS 这类），成员本身不会是空值。"""
    return cast("list[str]", values)

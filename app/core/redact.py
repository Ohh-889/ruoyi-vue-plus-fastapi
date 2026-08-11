"""什么算敏感字段，以及怎么把它盖掉。

操作日志把请求体落库、访问日志把 query 参数写进日志，两处必须用同一份判断。不一致的话
同一个值会在一处是掩码、在另一处是明文，脱敏就等于没做。

判断只按 key 名，不看值。认不出 key 的内容（非结构化 body）没法脱敏，那种内容的处置由
调用方决定，这里不提供"尽力而为"的版本。
"""

from __future__ import annotations

from typing import Any

MASK = "***"

# 嵌套结构的递归深度上限，防止构造出来的超深 JSON 打爆栈。
MAX_DEPTH = 6

# 全局敏感字段黑名单，按子串匹配，所以 oldPassword / access_token 都能覆盖到。
SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "token",
        "secret",
        "credential",
        "authorization",
        "private_key",
        "apikey",
        "api_key",
    }
)


def is_sensitive(key: str, exclude: frozenset[str] = frozenset()) -> bool:
    """这个字段名该不该盖掉。exclude 是调用方补充的业务敏感字段，按全名精确匹配。"""
    lowered = key.lower()
    return lowered in exclude or any(token in lowered for token in SENSITIVE_KEYS)


def scrub(value: Any, exclude: frozenset[str] = frozenset(), _depth: int = 0) -> Any:
    """递归把敏感字段的值换成掩码，结构本身保留。"""
    if _depth >= MAX_DEPTH:
        return "<嵌套过深>"
    if isinstance(value, dict):
        return {
            key: MASK if is_sensitive(str(key), exclude) else scrub(item, exclude, _depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [scrub(item, exclude, _depth + 1) for item in value]
    return value

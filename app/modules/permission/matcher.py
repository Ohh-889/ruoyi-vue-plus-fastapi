"""权限标识的匹配规则。纯函数，不碰 IO。

语义对齐 sa-token 的 `SaStrategy.hasElement` + `SaFoxUtil.vagueMatch`，前端 skyroc-admin
按钮显隐用的是同一套规则，三处判得不一样的表现是"按钮灰着但接口调得通"。

`*` 通配的是**任意长度的一段字符**，不是"一个冒号分段"。所以 `system:*` 覆盖
`system:user:list`，两者段数不同照样命中。按分段写会漏掉这一类授权，而它只在配了通配的
部署上才复现。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import StrEnum
from functools import lru_cache


class Mode(StrEnum):
    """要求多条权限时，是全都要有还是有其一即可。"""

    AND = "and"
    OR = "or"


@lru_cache(maxsize=512)
def _compiled(pattern: str) -> re.Pattern[str]:
    """把带 `*` 的标识编译成正则。

    逐段 escape 再用 `.*` 拼接，不是对整串做 replace：权限标识里的 `.` 会被正则当成任意
    字符，`a.b:*` 就会匹配上 `axb:read`。

    缓存住是因为持有的标识来自会话，同一批字符串每个请求都要编译一遍。
    """
    return re.compile("^" + ".*".join(re.escape(part) for part in pattern.split("*")) + "$")


def matches(owned: str, required: str) -> bool:
    """持有的一条标识能不能覆盖住要求的那条。"""
    if "*" not in owned:
        return owned == required
    return bool(_compiled(owned).match(required))


def has(owned: Iterable[str], required: str) -> bool:
    """持有的这一组标识里，有没有哪条覆盖得住要求的那条。

    先精确匹配再逐条通配，和 sa-token 一样：绝大多数授权不含 `*`，一次集合查找就能判完，
    不必为它们走正则。
    """
    owned_set = owned if isinstance(owned, set) else set(owned)
    if not owned_set:
        return False
    if required in owned_set:
        return True
    return any(matches(pattern, required) for pattern in owned_set if "*" in pattern)


def satisfies(owned: Iterable[str], required: Iterable[str], *, mode: Mode = Mode.AND) -> bool:
    """一组要求满不满足。要求为空视为放行——没声明就是不限。"""
    owned_set = set(owned)
    required_list = list(required)
    if not required_list:
        return True
    if mode is Mode.OR:
        return any(has(owned_set, item) for item in required_list)
    return all(has(owned_set, item) for item in required_list)

"""保存角色的菜单授权时要问别的上下文的事。

只有一个方法、一个实现，按本项目的惯例是不该建端口的。这里建是为了**方向**：装配层的分层里
menu 排在 role 上面（menu 要 `RoleService` 才算得出一个人被授权了哪些菜单），role 反过来
import menu 的实现就把那条拓扑拧成了环。声明成 Protocol 之后 role 只认这个形状，实现由 menu
提供，在 `api/deps.py` 接上——和 tenant 开通租户时拿别的上下文是同一个套路。
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Protocol


class MenuHierarchy(Protocol):
    """菜单上下文：菜单树的形状。"""

    async def find_missing_ancestors(self, menu_ids: Collection[int]) -> list[int]:
        """这批菜单的上级目录里，有哪些没跟着一起提交。全都在就返回空列表。"""
        ...

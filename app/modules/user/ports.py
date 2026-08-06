"""用户模块要向外打听的事。

建号和授权时得先确认勾中的角色、岗位是真实存在、而且能挂到这个人身上的。那两张表都不是本
模块的，所以只声明要什么，实现由 role 和 post 模块给（`api/deps.py` 里接上）。

这里破例建了端口，不是为了对称：role 和 post 模块装配自己的 service 时都要用到
`UserService`，本模块再去 import 它们的 service 就成环了，测试里连对象都构造不出来。端口把
这条边掐断成单向。

两个端口没有合并成一个：角色能不能给某个人，判据在角色那边（超管角色只有超管本人能挂），
所以问法是"能不能给他"；岗位没有这条规则，问的只是"这批 id 在不在"。合成一个方法会让岗位
那边多出一个永远用不上的参数。
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Protocol


class RoleCatalog(Protocol):
    """角色目录。"""

    async def ensure_assignable_to(self, role_ids: Collection[int], *, user_id: int | None) -> None:
        """这批角色能不能挂到这个人身上，不能就抛。`user_id` 为 None 表示还没有具体的人。"""
        ...


class PostCatalog(Protocol):
    """岗位目录。"""

    async def existing_ids(self, post_ids: Collection[int]) -> set[int]:
        """这批 id 里哪些是还在的岗位。"""
        ...

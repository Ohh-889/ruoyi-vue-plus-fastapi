"""部门模块要向外打听的事。

两件：停用和删除之前，这个部门下还挂着谁；以及负责人那个 user_id 对应的是谁。人和岗位都不是
本模块的表，所以只声明要什么，实现由 user 和 post 模块给（`dependencies.py` 里接上）。

这里破例建了端口，不是为了对称：user 和 post 模块装配自己的 service 时要用到部门查询，部门
模块再去 import 它们的 service 就成环了，测试里连对象都构造不出来。端口把这两条边掐断成单向。
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Protocol


class DeptOccupancy(Protocol):
    """挂在部门下的东西：用户、岗位。"""

    async def exists_in_dept(self, dept_id: int) -> bool:
        """这个部门下还有没有。"""
        ...


class UserNames(Protocol):
    """用户 id 到显示名。部门的负责人存的是 id，列表和详情要显示成名字。"""

    async def nicknames_of(self, user_ids: Collection[int]) -> dict[int, str]:
        """批量取昵称，不存在或已删除的用户不出现在结果里。"""
        ...

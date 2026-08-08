"""开通一个新租户要请别的上下文做的事。

建一家租户不只是往 `sys_tenant` 插一行：它名下得有一个部门、一个管理员角色、一个能登进去
的账号，还要有一整套字典和参数配置，否则建完谁都进不去。这四样分别属于 dept、role、user、
dict / config 五个上下文，本模块只声明要什么，实现由它们各自给（`api/deps.py` 里接上）。

**这些方法都在调用方切好的租户上下文里执行**，实现不要自己去设 `tenant_id`：新行的归属由
`infra/db/scoping.py` 按上下文自动填，自己再填一遍反而会在填错时撞出 `CrossTenantWrite`。

端口按上下文分开而不是合成一个 `TenantProvisioning`：字典同步单独一条接口在用
（`GET /system/tenant/syncTenantDict`），和建租户不是同一件事，合起来会让那条接口拖上部门和
角色的装配。
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Protocol


class DeptProvisioning(Protocol):
    """部门上下文：新租户的根部门。"""

    async def create_root_dept(self, dept_name: str) -> int:
        """在当前租户下建一个顶级部门，返回部门 id。"""
        ...

    async def set_leader(self, dept_id: int, user_id: int) -> None:
        """把部门负责人设成这个人。建号之前部门就得存在，所以只能分两步。"""
        ...


class RoleProvisioning(Protocol):
    """角色上下文：新租户的管理员角色，以及套餐变更后的菜单重算。"""

    async def create_tenant_admin(self, dept_id: int, menu_ids: Sequence[int]) -> int:
        """在当前租户下建管理员角色，授予这批菜单并绑定数据范围到这个部门，返回角色 id。"""
        ...

    async def resync_package_menus(self, menu_ids: Sequence[int]) -> None:
        """按套餐重算当前租户所有角色的菜单授权。

        管理员角色整体换成这批菜单；其余角色只做减法，套餐里没有的菜单从它们身上摘掉，
        已经收窄过的授权不会被套餐重新放开。
        """
        ...


class UserProvisioning(Protocol):
    """用户上下文：新租户的管理员账号。"""

    async def create_tenant_admin(
        self, *, dept_id: int, role_id: int, username: str, password: str
    ) -> int:
        """在当前租户下建管理员账号并挂上这个角色，返回用户 id。`password` 是明文。"""
        ...


class TenantDataSeeding(Protocol):
    """字典和参数配置：把源租户有、目标租户没有的那些补齐。

    dict 和 config 两个模块各实现一份，形状一样所以共用这一个 Protocol。返回真正被写过东西
    的租户编号，调用方拿它决定清哪几家的缓存。
    """

    async def copy_missing(
        self, *, source_tenant_id: str, target_tenant_ids: Collection[str]
    ) -> set[str]:
        """把源租户的数据补进这些目标租户，已经有的不动，返回实际写过的租户编号。"""
        ...

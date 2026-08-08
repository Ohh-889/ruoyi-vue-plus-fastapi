"""角色模块对外的窄入口：新租户的管理员角色，以及套餐变更后的菜单重算。

单独一个文件，没有并进 `service.py` + `dependencies.py`：`RoleAdminService` 的装配要绕到 user
模块，而 user 模块的装配又要绕回 tenant，租户模块再去 import 角色的装配就成环了。这个文件只
碰 sys_role 和它那两张关联表，谁都能 import。

不走 `RoleAdminService.create`：那条路每次调用自己 commit 一次，而开通租户要整段成一个事务。

**新行的 `tenant_id` 不在这里填**，由调用方切好的租户上下文经 `infra/db/scoping.py` 自动补。
`resync_package_menus` 同理，它查的是"当前租户的角色"，条件也由上下文自动补。

调用方认的是它自己声明的 Protocol（租户模块 `ports.py` 的 `RoleProvisioning`）。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep
from app.modules.role.constants import TENANT_ADMIN_ROLE_KEY
from app.modules.role.models import Role
from app.modules.role.repository import RoleRepository
from app.shared.enums import Status

# 开通租户时那个角色叫什么。标识用 TENANT_ADMIN_ROLE_KEY，权限判定认的是标识不是名字，
# 部署方把这个名字改成"超级管理员"也不会影响任何判断。
TENANT_ADMIN_ROLE_NAME = "管理员"

# 它排在租户角色列表的第一位。
TENANT_ADMIN_ROLE_SORT = 1


class RoleProvisioning:
    """新租户的管理员角色，加套餐变更后的菜单重算。"""

    def __init__(self, session: AsyncSession, repository: RoleRepository) -> None:
        self._session = session
        self._repository = repository

    async def create_tenant_admin(self, dept_id: int, menu_ids: Sequence[int]) -> int:
        """建管理员角色，授予这批菜单，返回角色 id。不提交。

        数据范围留在默认的"全部数据"上，和 RuoYi 一致：这个角色就是这家租户的管理员，看得见
        自己租户的全部数据（跨租户由 `infra/db/scoping.py` 那一层挡着，不归数据范围管）。

        仍然写一条角色—部门绑定：数据范围以后被改成"自定义"时，根部门是已经勾好的那个，
        否则改完的那一刻这个角色什么都看不见。
        """
        role = Role(
            role_name=TENANT_ADMIN_ROLE_NAME,
            role_key=TENANT_ADMIN_ROLE_KEY,
            role_sort=TENANT_ADMIN_ROLE_SORT,
            status=Status.NORMAL,
        )
        await self._repository.add(role)
        await self._repository.replace_menu_bindings(role.id, menu_ids)
        await self._repository.replace_dept_bindings(role.id, [dept_id])
        return role.id

    async def resync_package_menus(self, menu_ids: Sequence[int]) -> None:
        """按套餐重算当前租户所有角色的菜单授权。不提交。

        管理员角色整体换成这批菜单，其余角色只做减法。这条不对称是 RuoYi 的行为，也说得通：
        套餐缩水时所有人都必须跟着收窄，否则租户还留着已经不该有的功能；套餐扩容时别的角色
        不自动放开，那是管理员自己分配过的范围，凭空多出菜单等于把他的分配覆盖掉。
        """
        others: list[int] = []
        for role in await self._repository.find_all_in_tenant():
            if role.role_key == TENANT_ADMIN_ROLE_KEY:
                await self._repository.replace_menu_bindings(role.id, menu_ids)
            else:
                others.append(role.id)
        await self._repository.delete_menu_bindings_outside(others, menu_ids)


def get_role_provisioning(session: SessionDep) -> RoleProvisioning:
    return RoleProvisioning(session, RoleRepository(session))


RoleProvisioningDep = Annotated[RoleProvisioning, Depends(get_role_provisioning)]

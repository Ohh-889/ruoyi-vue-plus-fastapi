"""部门模块对外的窄入口：给新开通的租户建根部门。

单独一个文件，没有并进 `service.py` + `dependencies.py`：租户模块开通新租户时要用它，而
`DeptAdminService` 的装配又要绕到 user 和 post 两个模块，两边互相 import 会成环。这个文件
只碰 sys_dept 一张表，谁都能 import。理由和 `app/modules/user/directory.py` 是同一条。

不走 `DeptAdminService.create`：那条路每次调用自己 commit 一次，而开通租户要整段成一个事务，
中途失败得连租户行一起回滚。它还会查重名、查上级状态，那些对一张空表没有意义。

**新行的 `tenant_id` 不在这里填**，由调用方切好的租户上下文经 `infra/db/scoping.py` 自动补。

调用方认的是它自己声明的 Protocol（租户模块 `ports.py` 的 `DeptProvisioning`），这里不继承
任何东西。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep
from app.modules.dept.exceptions import DeptNotFound
from app.modules.dept.models import Dept
from app.modules.dept.repository import DeptRepository


class DeptProvisioning:
    """新租户的根部门。"""

    def __init__(self, session: AsyncSession, repository: DeptRepository) -> None:
        self._session = session
        self._repository = repository

    async def create_root_dept(self, dept_name: str) -> int:
        """建一个顶级部门，返回部门 id。不提交。

        `attach_to(None)` 而不是自己填 parent_id 和 ancestors：那两列只能一起改，分开填漏一个
        的话，按 ancestors 查子树和按 parent_id 查直接下级会给出两套互相矛盾的结果。
        """
        dept = Dept(dept_name=dept_name)
        dept.attach_to(None)
        await self._repository.add(dept)
        return dept.id

    async def set_leader(self, dept_id: int, user_id: int) -> None:
        """把部门负责人设成这个人。不提交。"""
        dept = await self._repository.find_by_id(dept_id)
        if dept is None:
            raise DeptNotFound(dept_id)
        dept.leader = user_id
        await self._session.flush()


def get_dept_provisioning(session: SessionDep) -> DeptProvisioning:
    return DeptProvisioning(session, DeptRepository(session))


DeptProvisioningDep = Annotated[DeptProvisioning, Depends(get_dept_provisioning)]

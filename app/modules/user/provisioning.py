"""用户模块对外的第三个入口：给新开通的租户建管理员账号。

单独一个文件，理由和 `directory.py` / `occupancy.py` 是同一条：`UserAdminService` 的装配要绕到
tenant、role、post、dict 四个模块，租户模块再去 import 它就成环了。这个文件只碰 sys_user 和
sys_user_role 两张表。

不走 `UserAdminService.create`：那条路每次调用自己 commit 一次，而开通租户要整段成一个事务；
它还会问租户"人数到上限没有"，而这一刻租户刚建出来，问的正是自己。

**新行的 `tenant_id` 不在这里填**，由调用方切好的租户上下文经 `infra/db/scoping.py` 自动补。

调用方认的是它自己声明的 Protocol（租户模块 `ports.py` 的 `UserProvisioning`）。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep
from app.core.security import hash_password
from app.modules.user.models import User
from app.modules.user.repository import UserRepository
from app.shared.enums import Status


class UserProvisioning:
    """新租户的管理员账号。"""

    def __init__(self, session: AsyncSession, repository: UserRepository) -> None:
        self._session = session
        self._repository = repository

    async def create_tenant_admin(
        self, *, dept_id: int, role_id: int, username: str, password: str
    ) -> int:
        """建管理员账号并挂上这个角色，返回用户 id。不提交。

        昵称先跟账号名一样，和 RuoYi 一致：开通表单上只填账号和密码，编不出一个更像人名的
        默认值，让本人登进去自己改。

        不查账号名是否被占：新租户名下一个用户都没有，而账号名的唯一性是租户内的。
        """
        user = User(username=username, nickname=username, dept_id=dept_id)
        user.password = hash_password(password)
        user.status = Status.NORMAL
        await self._repository.add(user)
        await self._repository.replace_role_bindings(user.id, [role_id])
        return user.id


def get_user_provisioning(session: SessionDep) -> UserProvisioning:
    return UserProvisioning(session, UserRepository(session))


UserProvisioningDep = Annotated[UserProvisioning, Depends(get_user_provisioning)]

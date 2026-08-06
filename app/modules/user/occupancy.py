"""用户模块对外的第二个入口：某个部门下还有没有人。

单独一个文件，没有并进 `service.py` + `dependencies.py`：装配 `UserService` 要用到部门模块
（用户列表要显示部门名），部门模块装配自己的写用例又要用到这条判断，两边的 `dependencies.py`
互相 import 会成环。这个文件只碰 sys_user 一张表，谁都能 import。

部门模块认的是它自己 `ports.py` 里的 Protocol，这里不继承任何东西。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.user.repository import UserRepository


class UserDeptOccupancy:
    """部门下有没有用户。"""

    def __init__(self, repository: UserRepository) -> None:
        self._repository = repository

    async def exists_in_dept(self, dept_id: int) -> bool:
        return await self._repository.exists_in_dept(dept_id)


def get_user_dept_occupancy(session: SessionDep) -> UserDeptOccupancy:
    return UserDeptOccupancy(UserRepository(session))


UserDeptOccupancyDep = Annotated[UserDeptOccupancy, Depends(get_user_dept_occupancy)]

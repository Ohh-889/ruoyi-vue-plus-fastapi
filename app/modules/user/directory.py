"""用户模块对外的窄入口：按 id 取显示用的名字。

单独一个文件，没有并进 `service.py` + `dependencies.py`：装配 `UserService` 要用到部门模块
（用户列表要显示部门名），部门模块查部门时又要把负责人的 id 显示成名字，两边的装配互相
import 会成环。这个文件只碰 sys_user 一张表，谁都能 import。理由和 `occupancy.py` 是同一条。

调用方认的是它自己声明的 Protocol（部门模块是 `ports.py` 的 `UserNames`），这里不继承任何东西。
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.user.repository import UserRepository


class UserDirectory:
    """用户 id 到昵称。"""

    def __init__(self, repository: UserRepository) -> None:
        self._repository = repository

    async def nicknames_of(self, user_ids: Collection[int]) -> dict[int, str]:
        return await self._repository.find_nicknames(user_ids)


def get_user_directory(session: SessionDep) -> UserDirectory:
    return UserDirectory(UserRepository(session))


UserDirectoryDep = Annotated[UserDirectory, Depends(get_user_directory)]

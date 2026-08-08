"""用户模块对外的窄入口：这个人是不是超管。

单独一个文件，理由和 `directory.py` / `occupancy.py` 一样：装配 `UserService` 要拖上部门模块
整条链，而调用方只需要读 sys_user 一行。这个文件只碰这一张表，谁都能 import。

`get_user_authority` 直接接一个会话，所以脱离请求也能用：WebSocket 的依赖在连接建立时只解析
一次，把会话注进去会让它跟着连接活几个小时，几十条长连接就能耗光连接池。需要判定的时候自己
开一个短会话调它。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.user.repository import UserRepository


class UserAuthority:
    """账号自带的权限判定。"""

    def __init__(self, repository: UserRepository) -> None:
        self._repository = repository

    async def is_super_admin(self, user_id: int) -> bool:
        """是不是超管，账号已经不在了也算不是。

        判定只看 id，和 `UserService.is_super_admin` 是同一条规则，同样是角色模块落地前的
        过渡。角色模块接上之后两处一起改。
        """
        user = await self._repository.find_by_id(user_id)
        return user is not None and user.is_super_admin


def get_user_authority(session: SessionDep) -> UserAuthority:
    return UserAuthority(UserRepository(session))


UserAuthorityDep = Annotated[UserAuthority, Depends(get_user_authority)]

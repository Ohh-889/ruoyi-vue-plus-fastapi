"""装配：把用户管理的写用例需要的东西接上。

写用例单独在这里装，查询那一路留在模块根上的 `dependencies.py`：`UserServiceDep` 被 auth、
role、post、menu 四个模块 import，而这里要 import 回 role 和 post 的装配。两样放在同一个
文件里，`user.dependencies → role.dependencies → user.dependencies` 直接成环。

`api/deps.py` 只有本模块的路由 import，所以这条边到此为止。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.config import get_settings
from app.modules.auth.api.deps import CurrentUserDep
from app.modules.dept.dependencies import DeptServiceDep
from app.modules.dict.api.deps import DictDataServiceDep
from app.modules.post.api.deps import PostServiceDep
from app.modules.role.dependencies import RoleServiceDep
from app.modules.tenant.dependencies import TenantServiceDep
from app.modules.user.api.binding import UserBindingLoader
from app.modules.user.api.labels import UserLabels, load_user_labels
from app.modules.user.dependencies import UserServiceDep
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserAdminService


def get_user_admin_service(
    session: SessionDep,
    depts: DeptServiceDep,
    tenants: TenantServiceDep,
    roles: RoleServiceDep,
    posts: PostServiceDep,
) -> UserAdminService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return UserAdminService(
        session,
        UserRepository(session),
        depts,
        tenants,
        roles,
        posts,
        import_password=get_settings().user_import_default_password,
    )


UserAdminServiceDep = Annotated[UserAdminService, Depends(get_user_admin_service)]


def get_user_binding_loader(
    users: UserServiceDep, roles: RoleServiceDep, posts: PostServiceDep
) -> UserBindingLoader:
    return UserBindingLoader(users, roles, posts)


UserBindingLoaderDep = Annotated[UserBindingLoader, Depends(get_user_binding_loader)]


async def get_user_labels(dicts: DictDataServiceDep) -> UserLabels:
    return await load_user_labels(dicts)


UserLabelsDep = Annotated[UserLabels, Depends(get_user_labels)]


@dataclass(frozen=True, slots=True)
class InfoCaller:
    """打 `getInfo` 的是谁，外加是不是超管。超管不挂角色也拿到全部权限。"""

    user_id: int
    is_super_admin: bool


async def get_info_caller(session: CurrentUserDep, users: UserServiceDep) -> InfoCaller:
    """当前登录者。自己组一个而不是用 auth 的 `SuperAdminFlagDep`：那个依赖走的是"可匿名"
    的那条路，和 `CurrentUserDep` 一起声明会把令牌解两遍。
    """
    return InfoCaller(
        user_id=session.user_id,
        is_super_admin=await users.is_super_admin(session.user_id),
    )


InfoCallerDep = Annotated[InfoCaller, Depends(get_info_caller)]

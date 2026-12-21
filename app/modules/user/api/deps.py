"""装配：把用户管理的写用例需要的东西接上。

写用例单独在这里装，查询那一路留在模块根上的 `dependencies.py`：`UserServiceDep` 被 auth、
role、post、menu 四个模块 import，而这里要 import 回 role 和 post 的装配。两样放在同一个
文件里，`user.dependencies → role.dependencies → user.dependencies` 直接成环。

`api/deps.py` 只有本模块的路由 import，所以这条边到此为止。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.config import get_settings
from app.modules.config.dependencies import ConfigServiceDep
from app.modules.dept.dependencies import DeptServiceDep
from app.modules.dict.dependencies import DictDataServiceDep
from app.modules.oss.dependencies import OssServiceDep
from app.modules.post.dependencies import PostServiceDep
from app.modules.role.dependencies import RoleServiceDep
from app.modules.tenant.dependencies import TenantServiceDep
from app.modules.user.api.avatars import OssAvatarStore
from app.modules.user.api.binding import UserBindingLoader
from app.modules.user.api.labels import UserLabels, load_user_labels
from app.modules.user.dependencies import UserServiceDep
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserAdminService, UserProfileService


def get_user_admin_service(
    session: SessionDep,
    depts: DeptServiceDep,
    tenants: TenantServiceDep,
    roles: RoleServiceDep,
    posts: PostServiceDep,
    configs: ConfigServiceDep,
) -> UserAdminService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上。
    # 导入的初始密码按租户配在参数表里，用例导入时自己读；USER_IMPORT_DEFAULT_PASSWORD 只在
    # 那张表里没有这个键名或值为空时兜底
    return UserAdminService(
        session,
        UserRepository(session),
        depts,
        tenants,
        roles,
        posts,
        configs,
        import_password_default=get_settings().user_import_default_password,
    )


UserAdminServiceDep = Annotated[UserAdminService, Depends(get_user_admin_service)]


def get_avatar_store(oss: OssServiceDep) -> OssAvatarStore:
    return OssAvatarStore(oss)


# 个人中心换头像用。别的地方要存文件直接拿 oss 的 `OssServiceDep`，别绕这一层
AvatarStoreDep = Annotated[OssAvatarStore, Depends(get_avatar_store)]


def get_user_profile_service(
    session: SessionDep, depts: DeptServiceDep, avatars: AvatarStoreDep
) -> UserProfileService:
    # service、仓储和文件库共用这一个会话对象，事务边界因此落在用例上
    return UserProfileService(session, UserRepository(session), depts, avatars)


# 个人中心那几条路由用，别的模块要"改某个人的资料"该走 UserAdminService
UserProfileServiceDep = Annotated[UserProfileService, Depends(get_user_profile_service)]


def get_user_binding_loader(
    users: UserServiceDep, roles: RoleServiceDep, posts: PostServiceDep, oss: OssServiceDep
) -> UserBindingLoader:
    return UserBindingLoader(users, roles, posts, oss)


UserBindingLoaderDep = Annotated[UserBindingLoader, Depends(get_user_binding_loader)]


async def get_user_labels(dicts: DictDataServiceDep) -> UserLabels:
    return await load_user_labels(dicts)


UserLabelsDep = Annotated[UserLabels, Depends(get_user_labels)]

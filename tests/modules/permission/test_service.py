"""算授权的那条真链路：user → role → menu → sqlite。

别处的路由测试都是把算好的授权直接摆进会话（授权本来就是签发令牌时算完存下来的），所以
"到底算得对不对"只有这里覆盖得到。接的都是真实的邻居 service，跨模块那两步也要跑到。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.menu.constants import ALL_PERMISSIONS, MenuType
from app.modules.menu.dependencies import get_menu_service
from app.modules.menu.models import Menu
from app.modules.permission.dependencies import get_permission_service
from app.modules.permission.service import PermissionService
from app.modules.role.api.deps import get_role_service
from app.modules.role.constants import SUPER_ADMIN_ROLE_KEY
from app.modules.role.models import Role, RoleMenu
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.modules.tenant.service import TenantService
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.directory import UserDirectory
from app.modules.user.models import User, UserRole
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from app.shared.enums import Status

NORMAL_USER_ID = 7
OPS_ROLE_ID = 2
OPS_ROLE_KEY = "ops"


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> PermissionService:
    """走真实的装配函数，不自己 new。

    `get_permission_service` 只被 auth 的签发流程用到，而那条路要 redis，测起来太重。
    从这里接进去，装配少接一个 service 或者接错了对象，这一整个文件会当场红掉。
    """
    depts = DeptService(DeptRepository(session), UserDirectory(UserRepository(session)))
    users = UserService(session, UserRepository(session), depts)
    roles = get_role_service(session, users, depts)  # type: ignore[arg-type]
    tenants = TenantService(
        TenantRepository(session), TenantPackageRepository(session), enabled=True
    )
    menus = get_menu_service(session, roles, tenants)
    return get_permission_service(users, roles, menus)  # type: ignore[arg-type]


def a_menu(menu_id: int, perms: str | None, *, status: Status = Status.NORMAL) -> Menu:
    return Menu(
        id=menu_id,
        parent_id=0,
        menu_name=f"菜单{menu_id}",
        menu_type=MenuType.BUTTON,
        perms=perms,
        status=status,
    )


async def seed(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    await session.commit()


async def a_normal_user_holding_ops(session: AsyncSession, *menus: Menu) -> None:
    """一个挂着运维角色的普通账号，角色授权到给定的这几条菜单。"""
    await seed(
        session,
        User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
        Role(
            id=OPS_ROLE_ID,
            tenant_id=DEFAULT_TENANT_ID,
            role_name="运维",
            role_key=OPS_ROLE_KEY,
            role_sort=1,
        ),
        UserRole(user_id=NORMAL_USER_ID, role_id=OPS_ROLE_ID),
        *menus,
        *(RoleMenu(role_id=OPS_ROLE_ID, menu_id=menu.id) for menu in menus),
    )


async def test_the_super_admin_gets_the_wildcard_without_holding_any_role(
    service: PermissionService, session: AsyncSession
) -> None:
    """装完系统的初始状态：1 号账号一个角色都没挂，也要拿到全部权限。

    按角色算的话第一个进去的人满屏按钮都是灰的，连给自己授权的入口都点不动。
    """
    await seed(session, User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"))

    authority = await service.authority_of(SUPER_ADMIN_ID)

    assert authority.permissions == [ALL_PERMISSIONS]
    assert SUPER_ADMIN_ROLE_KEY in authority.roles


async def test_a_role_holder_gets_exactly_the_codes_on_the_menus_granted_to_it(
    service: PermissionService, session: AsyncSession
) -> None:
    await a_normal_user_holding_ops(
        session, a_menu(10, "system:post:list"), a_menu(11, "system:post:add")
    )
    await seed(session, a_menu(12, "system:user:remove"))  # 没授权给这个角色

    authority = await service.authority_of(NORMAL_USER_ID)

    assert authority.permissions == ["system:post:add", "system:post:list"]
    assert authority.roles == [OPS_ROLE_KEY]


async def test_a_disabled_menu_stops_granting_its_code(
    service: PermissionService, session: AsyncSession
) -> None:
    """停用一条菜单等于收回它上面的权限，不用再去动角色授权。"""
    await a_normal_user_holding_ops(
        session,
        a_menu(10, "system:post:list"),
        a_menu(11, "system:post:add", status=Status.DISABLED),
    )

    authority = await service.authority_of(NORMAL_USER_ID)

    assert authority.permissions == ["system:post:list"]


async def test_menus_without_a_code_do_not_leak_an_empty_string(
    service: PermissionService, session: AsyncSession
) -> None:
    """目录和一部分菜单的权限标识列是 NULL 或空串。

    混一个空串进去等于凭空多出一条谁都匹配不上的权限，而前端把这个集合原样当成"我有哪些
    权限"来判显隐。
    """
    await a_normal_user_holding_ops(
        session, a_menu(10, "system:post:list"), a_menu(11, None), a_menu(12, "")
    )

    authority = await service.authority_of(NORMAL_USER_ID)

    assert authority.permissions == ["system:post:list"]


async def test_an_account_without_any_role_gets_nothing(
    service: PermissionService, session: AsyncSession
) -> None:
    await seed(session, User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"))

    authority = await service.authority_of(NORMAL_USER_ID)

    assert authority.permissions == []
    assert authority.roles == []

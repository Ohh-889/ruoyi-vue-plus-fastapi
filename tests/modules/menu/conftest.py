from collections.abc import AsyncIterator, Collection

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.menu.constants import CacheMode, FrameMode, MenuType, MenuVisibility
from app.modules.menu.models import Menu
from app.modules.menu.repository import MenuRepository
from app.modules.menu.service import MenuService
from app.modules.role.models import Role, RoleMenu
from app.modules.role.repository import RoleRepository
from app.modules.role.service import RoleService
from app.modules.tenant.models import TenantPackage
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.modules.tenant.service import TenantService
from app.modules.user.directory import UserDirectory
from app.modules.user.models import UserRole
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from app.shared.enums import Status


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    # 关掉 RETURNING，让 sqlite 的写入行为和 MySQL 一致：服务端默认值（created_at）在
    # INSERT 之后不会跟着回来，用例得自己回读。开着的话这一整类问题在测试里全绿，一上
    # MySQL 就是 MissingGreenlet。
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> MenuService:
    """接的都是真实的邻居 service：跨模块那几步（角色授权、解绑、套餐）也要跑到。"""
    depts = DeptService(DeptRepository(session), UserDirectory(UserRepository(session)))
    users = UserService(session, UserRepository(session), depts)
    roles = RoleService(RoleRepository(session), users, depts)
    tenants = TenantService(
        TenantRepository(session), TenantPackageRepository(session), enabled=True
    )
    return MenuService(session, MenuRepository(session), roles, tenants)


def a_menu(
    menu_id: int,
    *,
    parent_id: int = 0,
    name: str = "菜单",
    menu_type: MenuType = MenuType.MENU,
    path: str = "",
    component: str | None = None,
    order_num: int = 1,
    is_frame: FrameMode = FrameMode.INTERNAL,
    is_cache: CacheMode = CacheMode.CACHED,
    visible: MenuVisibility = MenuVisibility.VISIBLE,
    status: Status = Status.NORMAL,
    perms: str | None = None,
    icon: str = "#",
    query_param: str | None = None,
    remark: str = "",
) -> Menu:
    """一条填满了每个字段的菜单。属性算法要用到其中大半，漏一个就是 None 参与比较。"""
    return Menu(
        id=menu_id,
        parent_id=parent_id,
        menu_name=name,
        menu_type=menu_type,
        path=path,
        component=component,
        order_num=order_num,
        is_frame=is_frame,
        is_cache=is_cache,
        visible=visible,
        status=status,
        perms=perms,
        icon=icon,
        query_param=query_param,
        remark=remark,
    )


async def store(session: AsyncSession, *menus: Menu) -> None:
    session.add_all(menus)
    await session.commit()


async def a_role(
    session: AsyncSession,
    role_id: int,
    *,
    menu_ids: Collection[int] = (),
    check_strictly: bool = True,
    status: Status = Status.NORMAL,
) -> Role:
    role = Role(
        id=role_id,
        tenant_id=DEFAULT_TENANT_ID,
        role_name=f"角色{role_id}",
        role_key=f"role{role_id}",
        role_sort=role_id,
        menu_check_strictly=check_strictly,
        status=status,
    )
    session.add(role)
    session.add_all(RoleMenu(role_id=role_id, menu_id=menu_id) for menu_id in menu_ids)
    await session.commit()
    return role


async def a_package(
    session: AsyncSession,
    package_id: int,
    *,
    menu_ids: str,
    check_strictly: bool = True,
) -> TenantPackage:
    package = TenantPackage(
        id=package_id,
        package_name=f"套餐{package_id}",
        menu_ids=menu_ids,
        menu_check_strictly=check_strictly,
    )
    session.add(package)
    await session.commit()
    return package


async def assign_role(session: AsyncSession, user_id: int, role_id: int) -> None:
    session.add(UserRole(user_id=user_id, role_id=role_id))
    await session.commit()

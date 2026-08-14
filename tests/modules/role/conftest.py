from collections.abc import AsyncIterator, Collection

import pytest
from fakeredis import FakeServer
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dept.models import Dept
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.menu.constants import MenuType
from app.modules.menu.hierarchy import MenuHierarchy
from app.modules.menu.models import Menu
from app.modules.role.constants import DataScope
from app.modules.role.models import Role, RoleDept, RoleMenu
from app.modules.role.repository import RoleRepository
from app.modules.role.service import RoleAdminService, RoleService
from app.modules.user.directory import UserDirectory
from app.modules.user.models import User, UserRole
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from app.shared.enums import Status
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    # 关掉 RETURNING，让 sqlite 的写入行为和 MySQL 一致：服务端默认值（created_at）在 INSERT
    # 之后不会跟着回来，用例得自己回读。开着的话这一整类问题在测试里全绿，一上 MySQL 就是
    # MissingGreenlet。
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> RoleService:
    # 用户和部门模块用真的：菜单授权、数据权限回显都是跨模块拼起来的，替身验不到
    depts = DeptService(DeptRepository(session), UserDirectory(UserRepository(session)))
    users = UserService(session, UserRepository(session), depts)
    return RoleService(RoleRepository(session), users, depts)


@pytest.fixture
async def redis() -> AsyncIterator[FakePrefixedRedis]:
    """一个用例一台 fakeredis。改数据权限、删角色都要清那份自定义部门缓存。"""
    client = FakePrefixedRedis(server=FakeServer(), key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def admin(session: AsyncSession, redis: FakePrefixedRedis) -> RoleAdminService:
    depts = DeptService(DeptRepository(session), UserDirectory(UserRepository(session)))
    users = UserService(session, UserRepository(session), depts)
    # menu 模块的实现用真的：菜单授权闭不闭合要照着 sys_menu 的树判，替身只会把这条规则
    # 复述一遍，改错了两边一起错。
    return RoleAdminService(session, RoleRepository(session), users, MenuHierarchy(session), redis)


async def a_menu(
    session: AsyncSession,
    menu_id: int,
    *,
    parent_id: int = 0,
    name: str | None = None,
    menu_type: MenuType = MenuType.MENU,
) -> Menu:
    """一条菜单。角色这边只关心它在树上挂在谁下面。"""
    menu = Menu(
        id=menu_id,
        parent_id=parent_id,
        menu_name=name or f"菜单{menu_id}",
        menu_type=menu_type,
        path=f"m{menu_id}",
    )
    session.add(menu)
    await session.flush()
    return menu


async def a_role(
    session: AsyncSession,
    role_id: int,
    *,
    name: str | None = None,
    key: str | None = None,
    menu_ids: Collection[int] = (),
    dept_ids: Collection[int] = (),
    status: Status = Status.NORMAL,
    data_scope: DataScope = DataScope.ALL,
    check_strictly: bool = True,
    dept_check_strictly: bool = True,
    deleted: bool = False,
) -> Role:
    role = Role(
        id=role_id,
        tenant_id=DEFAULT_TENANT_ID,
        role_name=name or f"角色{role_id}",
        role_key=key or f"role{role_id}",
        role_sort=role_id,
        status=status,
        data_scope=data_scope,
        menu_check_strictly=check_strictly,
        dept_check_strictly=dept_check_strictly,
    )
    if deleted:
        role.mark_deleted()
    session.add(role)
    session.add_all(RoleMenu(role_id=role_id, menu_id=menu_id) for menu_id in menu_ids)
    session.add_all(RoleDept(role_id=role_id, dept_id=dept_id) for dept_id in dept_ids)
    await session.commit()
    return role


async def a_dept(
    session: AsyncSession,
    dept_id: int,
    *,
    parent_id: int = 0,
    ancestors: str = "0",
    name: str = "部门",
    order_num: int = 0,
) -> None:
    session.add(
        Dept(
            id=dept_id,
            tenant_id=DEFAULT_TENANT_ID,
            parent_id=parent_id,
            ancestors=ancestors,
            dept_name=name,
            order_num=order_num,
        )
    )
    await session.commit()


async def assign_roles(session: AsyncSession, user_id: int, role_ids: Collection[int]) -> None:
    """把一个人挂到几个角色上。用户行也要有，别的用例查的是关联表加用户表。"""
    session.add(User(id=user_id, tenant_id=DEFAULT_TENANT_ID, username=f"u{user_id}"))
    session.add_all(UserRole(user_id=user_id, role_id=role_id) for role_id in role_ids)
    await session.commit()

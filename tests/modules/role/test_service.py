"""角色给出去的三样东西：谁有哪些菜单、一个角色勾着哪些菜单、菜单还有没有人用。"""

from collections.abc import AsyncIterator, Collection

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.role.exceptions import RoleNotFound
from app.modules.role.models import Role, RoleMenu
from app.modules.role.repository import RoleRepository
from app.modules.role.service import RoleService
from app.modules.user.models import UserRole
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from app.shared.enums import Status


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> RoleService:
    # 用户模块用真的：`menu_ids_of_user` 那两步查询是跨模块拼起来的，替身验不到
    users = UserService(session, UserRepository(session), DeptService(DeptRepository(session)))
    return RoleService(RoleRepository(session), users)


async def a_role(
    session: AsyncSession,
    role_id: int,
    *,
    menu_ids: Collection[int] = (),
    status: Status = Status.NORMAL,
    check_strictly: bool = True,
    deleted: bool = False,
) -> Role:
    role = Role(
        id=role_id,
        tenant_id=DEFAULT_TENANT_ID,
        role_name=f"角色{role_id}",
        role_key=f"role{role_id}",
        role_sort=role_id,
        status=status,
        menu_check_strictly=check_strictly,
    )
    if deleted:
        role.mark_deleted()
    session.add(role)
    session.add_all(RoleMenu(role_id=role_id, menu_id=menu_id) for menu_id in menu_ids)
    await session.commit()
    return role


async def test_a_users_menus_come_from_all_of_his_roles(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1, menu_ids=[100, 101])
    await a_role(session, 2, menu_ids=[101, 102])
    session.add_all([UserRole(user_id=7, role_id=1), UserRole(user_id=7, role_id=2)])
    await session.commit()

    assert sorted(await service.menu_ids_of_user(7)) == [100, 101, 102]


async def test_a_user_without_roles_has_no_menus(service: RoleService) -> None:
    assert await service.menu_ids_of_user(7) == []


async def test_a_deleted_role_grants_nothing(service: RoleService, session: AsyncSession) -> None:
    await a_role(session, 1, menu_ids=[100], deleted=True)
    session.add(UserRole(user_id=7, role_id=1))
    await session.commit()

    assert await service.menu_ids_of_user(7) == []


async def test_a_roles_selection_carries_its_check_strictly_flag(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1, menu_ids=[100, 101], check_strictly=False)

    selection = await service.menu_selection(1)

    assert sorted(selection.menu_ids) == [100, 101]
    assert selection.check_strictly is False


async def test_an_unknown_role_has_no_selection(service: RoleService) -> None:
    with pytest.raises(RoleNotFound):
        await service.menu_selection(404)


async def test_a_bound_menu_is_reported_as_in_use(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1, menu_ids=[100])

    assert await service.menu_in_use(100) is True
    assert await service.menu_in_use(101) is False


async def test_unbinding_leaves_the_other_menus_alone(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1, menu_ids=[100, 101])

    await service.unbind_menus([100])
    await session.commit()

    assert (await session.scalars(select(RoleMenu.menu_id))).all() == [101]

"""角色模块给租户开通用的窄入口。

租户隔离的监听器要真的装上：这两个方法一个都不写 `tenant_id`、一条 `WHERE tenant_id` 都没有，
全靠调用方切好的上下文。监听器没装上时它们照样跑得通，只是数据落进了错的租户。

种子行在没有租户上下文时写入，那时一个条件都不补，所以可以直接指定 `tenant_id`。
"""

from __future__ import annotations

from collections.abc import Collection, Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import DEFAULT_TENANT_ID, tenant_scope
from app.infra.db.scoping import install_tenant_scoping, uninstall_orm_scoping
from app.modules.role.constants import TENANT_ADMIN_ROLE_KEY
from app.modules.role.models import Role, RoleDept, RoleMenu
from app.modules.role.provisioning import RoleProvisioning
from app.modules.role.repository import RoleRepository
from app.shared.enums import Status

OTHER_TENANT = "000042"


@pytest.fixture
def scoping() -> Iterator[None]:
    install_tenant_scoping()

    yield

    # 监听器挂在 Session 类上是全进程生效的，不卸干净别的用例也开始被补条件
    uninstall_orm_scoping()


@pytest.fixture
def provisioning(session: AsyncSession) -> RoleProvisioning:
    return RoleProvisioning(session, RoleRepository(session))


async def seed_role(
    session: AsyncSession,
    role_id: int,
    *,
    key: str,
    tenant_id: str,
    menu_ids: Collection[int] = (),
) -> None:
    session.add(
        Role(
            id=role_id,
            tenant_id=tenant_id,
            role_name=f"角色{role_id}",
            role_key=key,
            role_sort=role_id,
            status=Status.NORMAL,
        )
    )
    session.add_all(RoleMenu(role_id=role_id, menu_id=menu_id) for menu_id in menu_ids)
    await session.commit()


async def menu_ids_of(session: AsyncSession, role_id: int) -> list[int]:
    stmt = select(RoleMenu.menu_id).where(RoleMenu.role_id == role_id).order_by(RoleMenu.menu_id)
    return list(await session.scalars(stmt))


async def test_the_admin_role_lands_in_the_tenant_being_provisioned(
    session: AsyncSession, provisioning: RoleProvisioning, scoping: None
) -> None:
    with tenant_scope(OTHER_TENANT):
        role_id = await provisioning.create_tenant_admin(100, [1, 2])
    await session.commit()

    role = await session.get_one(Role, role_id)
    assert (role.tenant_id, role.role_key) == (OTHER_TENANT, TENANT_ADMIN_ROLE_KEY)


async def test_the_admin_role_gets_the_packages_menus(
    session: AsyncSession, provisioning: RoleProvisioning, scoping: None
) -> None:
    with tenant_scope(OTHER_TENANT):
        role_id = await provisioning.create_tenant_admin(100, [1, 2])
    await session.commit()

    assert await menu_ids_of(session, role_id) == [1, 2]


async def test_the_root_dept_is_preselected_for_a_custom_data_scope(
    session: AsyncSession, provisioning: RoleProvisioning, scoping: None
) -> None:
    """数据范围以后被改成自定义时根部门要已经勾好，否则改完那一刻这个角色什么都看不见。"""
    with tenant_scope(OTHER_TENANT):
        role_id = await provisioning.create_tenant_admin(100, [])
    await session.commit()

    stmt = select(RoleDept.dept_id).where(RoleDept.role_id == role_id)
    assert list(await session.scalars(stmt)) == [100]


async def test_resync_replaces_the_admin_roles_menus(
    session: AsyncSession, provisioning: RoleProvisioning, scoping: None
) -> None:
    await seed_role(session, 10, key=TENANT_ADMIN_ROLE_KEY, tenant_id=OTHER_TENANT, menu_ids=[1, 2])

    with tenant_scope(OTHER_TENANT):
        await provisioning.resync_package_menus([2, 3])
    await session.commit()

    assert await menu_ids_of(session, 10) == [2, 3]


async def test_resync_only_takes_menus_away_from_other_roles(
    session: AsyncSession, provisioning: RoleProvisioning, scoping: None
) -> None:
    """套餐扩容时别的角色不自动放开：那是管理员分配过的范围，凭空多出菜单等于把它覆盖掉。"""
    await seed_role(session, 11, key="ops", tenant_id=OTHER_TENANT, menu_ids=[1, 2])

    with tenant_scope(OTHER_TENANT):
        await provisioning.resync_package_menus([2, 3])
    await session.commit()

    assert await menu_ids_of(session, 11) == [2]


async def test_an_empty_package_strips_every_role(
    session: AsyncSession, provisioning: RoleProvisioning, scoping: None
) -> None:
    await seed_role(session, 11, key="ops", tenant_id=OTHER_TENANT, menu_ids=[1, 2])

    with tenant_scope(OTHER_TENANT):
        await provisioning.resync_package_menus([])
    await session.commit()

    assert await menu_ids_of(session, 11) == []


async def test_resync_leaves_other_tenants_roles_alone(
    session: AsyncSession, provisioning: RoleProvisioning, scoping: None
) -> None:
    """这是租户隔离在这条路上唯一的防线：查角色那条语句自己不带 tenant_id。"""
    await seed_role(
        session, 12, key=TENANT_ADMIN_ROLE_KEY, tenant_id=DEFAULT_TENANT_ID, menu_ids=[1, 2, 3]
    )

    with tenant_scope(OTHER_TENANT):
        await provisioning.resync_package_menus([9])
    await session.commit()

    assert await menu_ids_of(session, 12) == [1, 2, 3]

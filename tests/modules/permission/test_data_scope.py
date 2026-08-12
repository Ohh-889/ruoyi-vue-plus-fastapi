"""六种数据范围各自解析成什么，以及那两份缓存。

对着 RuoYi 的 `DataScopeType` 一档一档验。接的是真实的 role 和 dept，缓存跑在 fakeredis 上：
解析结果直接决定谁能看见谁的数据，用替身把两个邻居都换掉就只剩下 match 语句本身了。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeServer
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.data_scope import RoleScope
from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dept.cache import invalidate_subtree_cache
from app.modules.dept.models import Dept
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.permission.data_scope import DataScopeService, UnknownDataScope
from app.modules.role.cache import invalidate_custom_depts_cache
from app.modules.role.constants import DataScope
from app.modules.role.models import Role, RoleDept
from app.modules.role.repository import RoleRepository
from app.modules.role.service import RoleDataScope, RoleService
from app.modules.user.directory import UserDirectory
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

USER_ID = 7
# 这个人挂在 101 上，101 是 100 的下级，102 是另一支
HOME_DEPT_ID = 101
ROLE_ID = 2


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        opened.add_all(
            [
                _dept(100, ancestors="0", parent_id=0),
                _dept(HOME_DEPT_ID, ancestors="0,100", parent_id=100),
                _dept(103, ancestors="0,100,101", parent_id=HOME_DEPT_ID),
                _dept(102, ancestors="0", parent_id=0),
                Role(
                    id=ROLE_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    role_name="运维",
                    role_key="ops",
                    role_sort=1,
                ),
                RoleDept(role_id=ROLE_ID, dept_id=102),
            ]
        )
        await opened.commit()
        yield opened

    await engine.dispose()


@pytest.fixture
async def redis() -> AsyncIterator[FakePrefixedRedis]:
    client = FakePrefixedRedis(server=FakeServer(), key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def service(session: AsyncSession, redis: FakePrefixedRedis) -> DataScopeService:
    depts = DeptService(DeptRepository(session), UserDirectory(UserRepository(session)))
    users = UserService(session, UserRepository(session), depts)
    return DataScopeService(redis, RoleService(RoleRepository(session), users, depts), depts)


def _dept(dept_id: int, *, ancestors: str, parent_id: int) -> Dept:
    return Dept(
        id=dept_id,
        tenant_id=DEFAULT_TENANT_ID,
        parent_id=parent_id,
        ancestors=ancestors,
        dept_name=f"部门{dept_id}",
        order_num=0,
    )


async def resolve(
    service: DataScopeService,
    *scopes: DataScope,
    dept_id: int | None = HOME_DEPT_ID,
    privileged: bool = False,
) -> tuple[RoleScope, ...] | None:
    return await service.resolve(
        user_id=USER_ID,
        dept_id=dept_id,
        roles=[RoleDataScope(role_id=ROLE_ID, data_scope=scope) for scope in scopes],
        privileged=privileged,
    )


async def test_an_administrator_is_not_restricted(service: DataScopeService) -> None:
    """对应 RuoYi 在 handler 开头那句 isSuperAdmin() || isTenantAdmin() 就 return where。"""
    assert await resolve(service, DataScope.SELF, privileged=True) is None


async def test_an_account_without_roles_is_not_restricted(service: DataScopeService) -> None:
    """RuoYi 遍历完空的角色集合后返回空串，等于放行。照抄了它。"""
    assert await resolve(service) is None


async def test_the_all_scope_drops_the_whole_filter(service: DataScopeService) -> None:
    assert await resolve(service, DataScope.ALL) is None


async def test_one_unrestricted_role_wins_over_the_others(service: DataScopeService) -> None:
    """有一个角色是全部数据权限，别的角色算出什么都不再重要。"""
    assert await resolve(service, DataScope.SELF, DataScope.ALL) is None


async def test_the_custom_scope_reads_the_authorized_departments(
    service: DataScopeService,
) -> None:
    assert await resolve(service, DataScope.CUSTOM) == (RoleScope(dept_ids=(102,)),)


async def test_the_department_scope_is_just_the_home_department(service: DataScopeService) -> None:
    assert await resolve(service, DataScope.DEPARTMENT) == (RoleScope(dept_ids=(HOME_DEPT_ID,)),)


async def test_an_account_without_a_department_sees_nothing(service: DataScopeService) -> None:
    """RuoYi 那边 #user.deptId 取到 null 时被换成 -1，拼出来同样是恒假的条件。"""
    assert await resolve(service, DataScope.DEPARTMENT, dept_id=None) == (RoleScope(dept_ids=()),)


async def test_the_subtree_scope_reaches_the_descendants(service: DataScopeService) -> None:
    assert await resolve(service, DataScope.DEPARTMENT_AND_BELOW) == (
        RoleScope(dept_ids=(HOME_DEPT_ID, 103)),
    )


async def test_the_self_scope_only_carries_the_user(service: DataScopeService) -> None:
    assert await resolve(service, DataScope.SELF) == (RoleScope(user_id=USER_ID),)


async def test_the_subtree_or_self_scope_carries_both(service: DataScopeService) -> None:
    assert await resolve(service, DataScope.DEPARTMENT_AND_BELOW_OR_SELF) == (
        RoleScope(dept_ids=(HOME_DEPT_ID, 103), user_id=USER_ID),
    )


async def test_every_role_contributes_its_own_scope(service: DataScopeService) -> None:
    assert await resolve(service, DataScope.DEPARTMENT, DataScope.SELF) == (
        RoleScope(dept_ids=(HOME_DEPT_ID,)),
        RoleScope(user_id=USER_ID),
    )


async def test_a_scope_nobody_can_explain_is_loud(service: DataScopeService) -> None:
    """库里存着一个不认识的值时报错而不是放行：放行等于静默地把数据权限关掉。"""
    with pytest.raises(UnknownDataScope):
        await service.resolve(
            user_id=USER_ID,
            dept_id=HOME_DEPT_ID,
            roles=[RoleDataScope(role_id=ROLE_ID, data_scope="9")],
            privileged=False,
        )


async def test_the_authorized_departments_are_cached(
    service: DataScopeService, session: AsyncSession, redis: FakePrefixedRedis
) -> None:
    await resolve(service, DataScope.CUSTOM)

    session.add(RoleDept(role_id=ROLE_ID, dept_id=100))
    await session.commit()

    assert await resolve(service, DataScope.CUSTOM) == (RoleScope(dept_ids=(102,)),)

    await invalidate_custom_depts_cache(redis, [ROLE_ID])

    assert await resolve(service, DataScope.CUSTOM) == (RoleScope(dept_ids=(100, 102)),)


async def test_the_subtree_is_cached(
    service: DataScopeService, session: AsyncSession, redis: FakePrefixedRedis
) -> None:
    await resolve(service, DataScope.DEPARTMENT_AND_BELOW)

    session.add(_dept(104, ancestors="0,100,101", parent_id=HOME_DEPT_ID))
    await session.commit()

    assert await resolve(service, DataScope.DEPARTMENT_AND_BELOW) == (
        RoleScope(dept_ids=(HOME_DEPT_ID, 103)),
    )

    await invalidate_subtree_cache(redis)

    assert await resolve(service, DataScope.DEPARTMENT_AND_BELOW) == (
        RoleScope(dept_ids=(HOME_DEPT_ID, 103, 104)),
    )

"""动态租户：超管把自己的数据视角切到别家租户。

redis 接的是 fakeredis 而不是替身：这条功能的关键正是那个 key 长什么样——跟着租户段走的话
切过去之后就再也清不掉。用 dict 顶替等于把要测的东西测掉了。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import DEFAULT_TENANT_ID, tenant_scope
from app.modules.tenant.dynamic import DynamicTenantStore
from app.modules.tenant.exceptions import TenantNotFound
from app.modules.tenant.repository import TenantRepository
from app.modules.tenant.service import DynamicTenantService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis
from tests.modules.tenant.conftest import make_tenant

ADMIN_ID = 1
OTHER_TENANT = "000042"


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    """按多租户部署的样子建客户端：开着 tenant_aware，普通 key 会带上租户段。"""
    client = FakePrefixedRedis(
        server=server, key_prefix=PREFIX, tenant_aware=True, decode_responses=True
    )
    yield client
    await client.aclose()


@pytest.fixture
async def raw(server: FakeServer) -> AsyncIterator[FakeAsyncRedis]:
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
async def known_tenant(session: AsyncSession) -> AsyncSession:
    session.add(make_tenant(OTHER_TENANT, id=2, company_name="蓝天科技"))
    await session.commit()
    return session


@pytest.fixture
def service(known_tenant: AsyncSession, redis: FakePrefixedRedis) -> DynamicTenantService:
    return DynamicTenantService(
        TenantRepository(known_tenant), DynamicTenantStore(redis), enabled=True
    )


async def test_switching_changes_which_tenant_later_requests_see(
    service: DynamicTenantService,
) -> None:
    await service.switch(ADMIN_ID, OTHER_TENANT)

    effective = await service.effective_tenant_id(
        user_id=ADMIN_ID, session_tenant_id=DEFAULT_TENANT_ID
    )

    assert effective == OTHER_TENANT


async def test_without_a_switch_the_session_tenant_wins(service: DynamicTenantService) -> None:
    effective = await service.effective_tenant_id(
        user_id=ADMIN_ID, session_tenant_id=DEFAULT_TENANT_ID
    )

    assert effective == DEFAULT_TENANT_ID


async def test_the_override_key_carries_no_tenant_segment(
    service: DynamicTenantService, raw: FakeAsyncRedis
) -> None:
    """这是本功能的要害：带上租户段的话，写它时上下文是超管的租户、清它时已经是切过去的那家，
    两次算出的 key 不同，人再也回不到自己的租户。
    """
    with tenant_scope(DEFAULT_TENANT_ID):
        await service.switch(ADMIN_ID, OTHER_TENANT)

    assert await raw.keys("*") == [f"{PREFIX}:global:dynamicTenant:{ADMIN_ID}"]


async def test_clearing_works_from_inside_the_switched_tenant(
    service: DynamicTenantService,
) -> None:
    """切过去之后再清，那时的租户上下文已经是目标租户了。"""
    await service.switch(ADMIN_ID, OTHER_TENANT)

    with tenant_scope(OTHER_TENANT):
        await service.clear(ADMIN_ID)

    effective = await service.effective_tenant_id(
        user_id=ADMIN_ID, session_tenant_id=DEFAULT_TENANT_ID
    )
    assert effective == DEFAULT_TENANT_ID


async def test_clearing_without_a_switch_still_succeeds(service: DynamicTenantService) -> None:
    """这条接口是幂等的：前端不该为了清一个可能不存在的状态先去查一次。"""
    await service.clear(ADMIN_ID)


async def test_switching_to_an_unknown_tenant_is_refused(
    service: DynamicTenantService,
) -> None:
    """少了这道检查，打错一个编号之后每个页面都是空的，界面上没有任何东西说明原因。"""
    with pytest.raises(TenantNotFound):
        await service.switch(ADMIN_ID, "999999")


async def test_single_tenant_deployments_never_touch_redis(
    known_tenant: AsyncSession, redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """关着多租户时这条功能整个不存在，每个已登录请求都要走一遍，不能白查一次 redis。"""
    service = DynamicTenantService(
        TenantRepository(known_tenant), DynamicTenantStore(redis), enabled=False
    )

    await service.switch(ADMIN_ID, OTHER_TENANT)
    effective = await service.effective_tenant_id(
        user_id=ADMIN_ID, session_tenant_id=DEFAULT_TENANT_ID
    )

    assert effective == DEFAULT_TENANT_ID
    assert await raw.keys("*") == []

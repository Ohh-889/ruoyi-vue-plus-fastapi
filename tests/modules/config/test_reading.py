"""代码按键名读参数的那条路：`value_of` 的兜底和 `flag_of`，以及读的是哪家租户的值。

租户隔离的监听器和 tenant_aware 的 redis 都要真的装上——这条路上"读错租户"有两种独立的
表现（查询不补条件、缓存 key 少一段租户号），任何一个装不上，用例照样绿。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import pytest
from fakeredis import FakeServer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import DEFAULT_TENANT_ID, tenant_scope
from app.infra.db.scoping import install_tenant_scoping, uninstall_orm_scoping
from app.modules.config.cache import ConfigCache
from app.modules.config.repository import ConfigRepository
from app.modules.config.service import ConfigService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis
from tests.modules.config.conftest import a_config, store

OTHER_TENANT = "000042"

REGISTER_KEY = "sys.account.registerUser"


@pytest.fixture
def scoping() -> Iterator[None]:
    install_tenant_scoping()

    yield

    # 监听器挂在 Session 类上是全进程生效的，不卸干净别的用例也开始被补条件
    uninstall_orm_scoping()


@pytest.fixture
async def tenant_redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    """多租户部署下的那个客户端：key 里带一段租户号。"""
    client = FakePrefixedRedis(
        server=server, key_prefix=PREFIX, tenant_aware=True, decode_responses=True
    )
    yield client
    await client.aclose()


@pytest.fixture
def tenant_service(session: AsyncSession, tenant_redis: FakePrefixedRedis) -> ConfigService:
    return ConfigService(session, ConfigRepository(session), ConfigCache(tenant_redis))


async def test_a_key_that_was_never_configured_falls_back_to_the_given_default(
    service: ConfigService,
) -> None:
    assert await service.value_of("sys.nobody.configured", default="123456") == "123456"


async def test_a_configured_key_wins_over_the_default(
    session: AsyncSession, service: ConfigService
) -> None:
    await store(session, a_config(1, config_value="654321"))

    assert await service.value_of("sys.user.initPassword", default="123456") == "654321"


async def test_migrated_password_ignores_the_cached_seed_value(
    session: AsyncSession, service: ConfigService, redis: FakePrefixedRedis
) -> None:
    """迁移只更新数据库。部署后第一次导入不能再用旧进程留下的初始密码。"""
    await store(session, a_config(1, config_value=""))
    await redis.set_json("config:sys.user.initPassword", "old-seed-password")

    assert await service.value_of("sys.user.initPassword") == ""


async def test_a_key_configured_empty_falls_back_too(
    session: AsyncSession, service: ConfigService
) -> None:
    """管理页上把值清空，等于"这一条没配"。留着空串会让导入建出一批登不进去的账号。"""
    await store(session, a_config(1, config_value=""))

    assert await service.value_of("sys.user.initPassword", default="123456") == "123456"


async def test_the_fallback_is_not_what_lands_in_the_cache(
    service: ConfigService, cache: ConfigCache
) -> None:
    """缓存里存的始终是库里的样子。存进兜底值的话，同一个键名换个兜底就得先清一遍缓存。"""
    await service.value_of("sys.user.initPassword", default="123456")

    assert await cache.get("sys.user.initPassword") == ""


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        ("true", True),
        ("TRUE", True),
        (" true ", True),
        ("false", False),
        # 备注里写的取值就 true / false 两个，填别的一律算关
        ("1", False),
        ("yes", False),
    ],
)
async def test_only_the_word_true_opens_a_flag(
    session: AsyncSession, service: ConfigService, configured: str, expected: bool
) -> None:
    await store(session, a_config(1, config_key=REGISTER_KEY, config_value=configured))

    assert await service.flag_of(REGISTER_KEY, default=not expected) is expected


async def test_a_flag_that_was_never_configured_falls_back_to_the_default(
    service: ConfigService,
) -> None:
    assert await service.flag_of(REGISTER_KEY, default=True) is True
    assert await service.flag_of("sys.another.switch", default=False) is False


async def test_each_tenant_reads_its_own_value(
    scoping: None, session: AsyncSession, tenant_service: ConfigService
) -> None:
    """同一个键名两家配得不一样，各读各的。

    两条断言缺一不可：只读一家的话，查询漏补租户条件也能碰巧读对。
    """
    default_row = a_config(1, config_value="123456")
    other_row = a_config(2, config_value="654321")
    other_row.tenant_id = OTHER_TENANT
    await store(session, default_row, other_row)

    with tenant_scope(DEFAULT_TENANT_ID):
        mine = await tenant_service.value_of("sys.user.initPassword")
    with tenant_scope(OTHER_TENANT):
        theirs = await tenant_service.value_of("sys.user.initPassword")

    assert (mine, theirs) == ("123456", "654321")


async def test_one_tenants_cached_value_does_not_leak_into_another(
    scoping: None, session: AsyncSession, tenant_service: ConfigService
) -> None:
    """承上：第二家读到的不能是第一家留在缓存里的那份。"""
    default_row = a_config(1, config_value="123456")
    other_row = a_config(2, config_value="654321")
    other_row.tenant_id = OTHER_TENANT
    await store(session, default_row, other_row)

    with tenant_scope(DEFAULT_TENANT_ID):
        await tenant_service.value_of("sys.user.initPassword")
    with tenant_scope(OTHER_TENANT):
        cached_after_the_other_read = await tenant_service.value_of("sys.user.initPassword")

    assert cached_after_the_other_read == "654321"

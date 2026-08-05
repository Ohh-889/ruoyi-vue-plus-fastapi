"""多租户部署下 key 里那一段租户号，对齐 RuoYi 的 TenantKeyPrefixHandler。"""

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app.core.tenant import tenant_scope

from .conftest import PREFIX, FakePrefixedRedis

TENANT = "000007"


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    """开了租户隔离的客户端。包根那个 fixture 是没开的，两种都要覆盖。"""
    client = FakePrefixedRedis(
        server=server, key_prefix=PREFIX, tenant_aware=True, decode_responses=True
    )
    yield client
    await client.aclose()


async def test_a_key_carries_the_current_tenant(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    with tenant_scope(TENANT):
        await redis.set("dict:sys_yes_no", "v")

    assert await raw.get(f"{PREFIX}:{TENANT}:dict:sys_yes_no") == "v"


async def test_another_tenant_cannot_read_it(redis: FakePrefixedRedis, raw: FakeAsyncRedis) -> None:
    with tenant_scope(TENANT):
        await redis.set("dict:sys_yes_no", "mine")

    with tenant_scope("000008"):
        assert await redis.get("dict:sys_yes_no") is None


async def test_the_caller_reads_back_the_key_it_wrote(redis: FakePrefixedRedis) -> None:
    """租户段是设施加的，调用方从头到尾只看得见自己那个 key。"""
    with tenant_scope(TENANT):
        await redis.set("dict:sys_yes_no", "v")

        assert await redis.get("dict:sys_yes_no") == "v"


async def test_without_a_tenant_context_the_key_is_unchanged(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """登录、发码这些拿到身份之前的操作因此读写同一批 key。"""
    await redis.set("dict:sys_yes_no", "v")

    assert await raw.get(f"{PREFIX}:dict:sys_yes_no") == "v"


async def test_a_global_key_ignores_the_tenant(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """会话和验证码在登录前写、在登录后被管理接口读，跟着租户走就会读不到。"""
    await redis.set("global:auth:token:abc", "v")

    with tenant_scope(TENANT):
        assert await redis.get("global:auth:token:abc") == "v"

    assert await raw.get(f"{PREFIX}:global:auth:token:abc") == "v"


async def test_scanning_returns_keys_without_either_prefix(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    with tenant_scope(TENANT):
        await redis.set("dict:a", "1")
        await redis.set("dict:b", "2")

        found = sorted([key async for key in redis.scan_iter(match="dict:*")])

    assert found == ["dict:a", "dict:b"]


async def test_scanning_global_keys_strips_only_the_client_prefix(
    redis: FakePrefixedRedis,
) -> None:
    """全局 key 写进去时没有租户段，扫回来时也不能多剥一层。"""
    await redis.set("global:auth:token:abc", "v")

    with tenant_scope(TENANT):
        found = [key async for key in redis.scan_iter(match="global:auth:*")]

    assert found == ["global:auth:token:abc"]


async def test_a_tenant_unaware_client_ignores_the_context(
    server: FakeServer, raw: FakeAsyncRedis
) -> None:
    """单租户部署（TENANT_ENABLED=false）里 key 一个字节都不变。"""
    client = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)

    with tenant_scope(TENANT):
        await client.set("dict:sys_yes_no", "v")
    await client.aclose()

    assert await raw.get(f"{PREFIX}:dict:sys_yes_no") == "v"

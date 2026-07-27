import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app.api.deps import get_redis
from app.infra.redis import (
    PrefixedRedis,
    close_redis_client,
    get_redis_client,
    set_redis_client,
)

from .conftest import PREFIX, FakePrefixedRedis


@pytest.fixture(autouse=True)
async def _reset_singleton():
    """别让单例在用例之间串味。"""
    set_redis_client(None)
    yield
    await close_redis_client()


def test_singleton_is_reused() -> None:
    assert get_redis_client() is get_redis_client()


def test_singleton_reads_settings() -> None:
    assert get_redis_client()._prefix == f"{PREFIX}:"


def test_dependency_returns_the_singleton() -> None:
    assert get_redis() is get_redis_client()


async def test_close_releases_and_allows_rebuild() -> None:
    first = get_redis_client()
    await close_redis_client()

    assert get_redis_client() is not first


async def test_set_redis_client_swaps_in_a_fake(server: FakeServer) -> None:
    """非 HTTP 场景（定时任务、CLI）靠这个换成 fakeredis。"""
    fake: PrefixedRedis = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    set_redis_client(fake)

    await get_redis_client().set("job:1", "done")

    raw = FakeAsyncRedis(server=server, decode_responses=True)
    assert await raw.get(f"{PREFIX}:job:1") == "done"
    await raw.aclose()

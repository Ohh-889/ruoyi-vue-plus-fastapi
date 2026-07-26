import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app.core.redis import PrefixedRedis, UnmappedCommandError

from .conftest import PREFIX, FakePrefixedRedis


async def test_set_get_adds_prefix(redis: FakePrefixedRedis, raw: FakeAsyncRedis) -> None:
    await redis.set("sess:abc", "v")

    assert await redis.get("sess:abc") == "v"
    assert await raw.get(f"{PREFIX}:sess:abc") == "v"
    assert await raw.get("sess:abc") is None


async def test_multi_key_commands(redis: FakePrefixedRedis, raw: FakeAsyncRedis) -> None:
    await redis.mset({"a": "1", "b": "2"})

    assert await redis.mget("a", "b") == ["1", "2"]
    assert await raw.mget(f"{PREFIX}:a", f"{PREFIX}:b") == ["1", "2"]
    assert await redis.exists("a", "b") == 2
    assert await redis.delete("a", "b") == 2


async def test_rename_maps_both_keys(redis: FakePrefixedRedis, raw: FakeAsyncRedis) -> None:
    await redis.set("old", "v")
    await redis.rename("old", "new")

    assert await raw.get(f"{PREFIX}:new") == "v"
    assert await raw.exists(f"{PREFIX}:old") == 0


async def test_expire_and_ttl(redis: FakePrefixedRedis) -> None:
    await redis.set("k", "v")
    await redis.expire("k", 60)

    assert 0 < await redis.ttl("k") <= 60


async def test_scan_strips_prefix_and_isolates(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    await redis.set("sess:a", "1")
    await redis.set("sess:b", "2")
    await raw.set("other-project:sess:c", "3")

    found = {key async for key in redis.scan_iter("sess:*")}

    assert found == {"sess:a", "sess:b"}


async def test_scan_without_match_only_sees_own_keys(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    await redis.set("mine", "1")
    await raw.set("theirs", "2")

    assert {key async for key in redis.scan_iter()} == {"mine"}


async def test_keys_strips_prefix(redis: FakePrefixedRedis, raw: FakeAsyncRedis) -> None:
    await redis.set("k1", "v")
    await raw.set("outside", "v")

    assert await redis.keys("*") == ["k1"]


async def test_scanned_key_round_trips(redis: FakePrefixedRedis) -> None:
    """scan 返回的 key 再喂回客户端时不能被二次加前缀。"""
    await redis.set("sess:a", "1")

    [key] = await redis.keys("sess:*")

    assert await redis.get(key) == "1"


async def test_eval_maps_declared_keys(redis: FakePrefixedRedis, raw: FakeAsyncRedis) -> None:
    await redis.eval("return redis.call('set', KEYS[1], ARGV[1])", 1, "lua:key", "v")

    assert await raw.get(f"{PREFIX}:lua:key") == "v"


async def test_lock_uses_prefixed_key(redis: FakePrefixedRedis, raw: FakeAsyncRedis) -> None:
    async with redis.lock("order:1", timeout=5):
        assert await raw.exists(f"{PREFIX}:order:1") == 1

    assert await raw.exists(f"{PREFIX}:order:1") == 0


async def test_pipeline_maps_keys(redis: FakePrefixedRedis, raw: FakeAsyncRedis) -> None:
    async with redis.pipeline() as pipe:
        pipe.set("p:1", "a")
        pipe.set("p:2", "b")
        await pipe.execute()

    assert await raw.mget(f"{PREFIX}:p:1", f"{PREFIX}:p:2") == ["a", "b"]


async def test_pipeline_rejects_scan(redis: FakePrefixedRedis) -> None:
    async with redis.pipeline() as pipe:
        with pytest.raises(NotImplementedError, match="pipeline"):
            pipe.scan(match="*")


async def test_unregistered_command_fails_fast(redis: FakePrefixedRedis) -> None:
    with pytest.raises(UnmappedCommandError, match="ZUNIONSTORE"):
        await redis.zunionstore("dest", ["a", "b"])


async def test_empty_prefix_is_passthrough(server: FakeServer) -> None:
    client = FakePrefixedRedis(server=server, key_prefix="", decode_responses=True)
    raw = FakeAsyncRedis(server=server, decode_responses=True)

    await client.set("plain", "v")

    assert await raw.get("plain") == "v"
    # 前缀为空时不做任何改写，未登记的命令也不该报错
    await client.zadd("scores", {"a": 1})
    await client.zunionstore("dest", ["scores"])

    await client.aclose()
    await raw.aclose()


async def test_prefix_normalises_trailing_colon(server: FakeServer) -> None:
    client = FakePrefixedRedis(server=server, key_prefix="app:", decode_responses=True)
    raw = FakeAsyncRedis(server=server, decode_responses=True)

    await client.set("k", "v")

    assert await raw.get("app:k") == "v"

    await client.aclose()
    await raw.aclose()


def test_from_url_does_not_leak_key_prefix_to_pool() -> None:
    """key_prefix 必须在传给 ConnectionPool 之前摘掉，否则会 TypeError。"""
    client = PrefixedRedis.from_url("redis://localhost:6379/0", key_prefix="skroc")

    assert client._prefix == "skroc:"

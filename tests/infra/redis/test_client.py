import asyncio
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from pydantic import BaseModel

from app.infra.redis import PrefixedPubSub, PrefixedRedis, UnmappedCommandError

from .conftest import PREFIX, FakePrefixedRedis


class Role(StrEnum):
    ADMIN = "admin"


class User(BaseModel):
    id: int
    name: str
    created_at: datetime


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


# --- JSON 存取 --------------------------------------------------------------


async def test_set_json_round_trips_a_dict(redis: FakePrefixedRedis) -> None:
    await redis.set_json("cfg", {"a": 1, "b": [1, 2], "c": None})

    assert await redis.get_json("cfg") == {"a": 1, "b": [1, 2], "c": None}


async def test_set_json_stores_under_the_prefix(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    await redis.set_json("cfg", {"a": 1})

    assert await raw.get(f"{PREFIX}:cfg") == '{"a":1}'


async def test_set_json_keeps_chinese_readable(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    await redis.set_json("cfg", {"名称": "张三"})

    assert await raw.get(f"{PREFIX}:cfg") == '{"名称":"张三"}'


async def test_set_json_serialises_pydantic_models(redis: FakePrefixedRedis) -> None:
    user = User(id=1, name="张三", created_at=datetime(2026, 7, 27, 10, 30))

    await redis.set_json("user:1", user)

    assert await redis.get_json("user:1") == {
        "id": 1,
        "name": "张三",
        "created_at": "2026-07-27T10:30:00",
    }


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (datetime(2026, 7, 27, 10, 30), "2026-07-27T10:30:00"),
        (date(2026, 7, 27), "2026-07-27"),
        (Decimal("19.99"), "19.99"),
        (UUID("00000000-0000-0000-0000-000000000001"), "00000000-0000-0000-0000-000000000001"),
        (Role.ADMIN, "admin"),
    ],
)
async def test_set_json_handles_common_non_json_types(
    redis: FakePrefixedRedis, value: object, expected: str
) -> None:
    await redis.set_json("k", {"v": value})

    assert await redis.get_json("k") == {"v": expected}


async def test_set_json_keeps_decimal_precision(redis: FakePrefixedRedis) -> None:
    """金额转 float 会丢精度，必须走字符串。"""
    await redis.set_json("price", {"amount": Decimal("0.1")})

    assert await redis.get_json("price") == {"amount": "0.1"}


async def test_set_json_serialises_sets_as_lists(redis: FakePrefixedRedis) -> None:
    await redis.set_json("tags", {"t": {"a"}})

    assert await redis.get_json("tags") == {"t": ["a"]}


async def test_set_json_rejects_unserialisable_types(redis: FakePrefixedRedis) -> None:
    with pytest.raises(TypeError, match="无法序列化"):
        await redis.set_json("k", {"f": object()})


async def test_set_json_applies_ttl(redis: FakePrefixedRedis) -> None:
    await redis.set_json("k", {"a": 1}, ex=60)

    assert 0 < await redis.ttl("k") <= 60


async def test_set_json_honours_nx(redis: FakePrefixedRedis) -> None:
    await redis.set_json("k", {"v": 1})

    assert await redis.set_json("k", {"v": 2}, nx=True) is None
    assert await redis.get_json("k") == {"v": 1}


async def test_get_json_returns_default_when_missing(redis: FakePrefixedRedis) -> None:
    assert await redis.get_json("nope") is None
    assert await redis.get_json("nope", default={}) == {}


async def test_get_model_validates_into_the_model(redis: FakePrefixedRedis) -> None:
    await redis.set_json("user:1", User(id=1, name="张三", created_at=datetime(2026, 7, 27)))

    user = await redis.get_model("user:1", User)

    assert user == User(id=1, name="张三", created_at=datetime(2026, 7, 27))


async def test_get_model_returns_none_when_missing(redis: FakePrefixedRedis) -> None:
    assert await redis.get_model("nope", User) is None


async def test_get_model_rejects_stale_cached_shape(redis: FakePrefixedRedis) -> None:
    """旧版本代码写进去的结构，读的时候就该炸，而不是等取字段时才 KeyError。"""
    await redis.set_json("user:1", {"id": 1})

    with pytest.raises(ValueError):
        await redis.get_model("user:1", User)


# --- 按模式批量删 -----------------------------------------------------------


async def test_delete_by_pattern_removes_only_matching_keys(redis: FakePrefixedRedis) -> None:
    await redis.set("cache:a", "1")
    await redis.set("cache:b", "2")
    await redis.set("sess:c", "3")

    deleted = await redis.delete_by_pattern("cache:*")

    assert deleted == 2
    assert await redis.exists("sess:c") == 1


async def test_delete_by_pattern_leaves_other_prefixes_alone(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    await redis.set("cache:a", "1")
    await raw.set("other-project:cache:a", "1")

    await redis.delete_by_pattern("cache:*")

    assert await raw.exists("other-project:cache:a") == 1


async def test_delete_by_pattern_returns_zero_when_nothing_matches(
    redis: FakePrefixedRedis,
) -> None:
    assert await redis.delete_by_pattern("nothing:*") == 0


async def test_delete_by_pattern_spans_multiple_chunks(redis: FakePrefixedRedis) -> None:
    for i in range(7):
        await redis.set(f"cache:{i}", "v")

    deleted = await redis.delete_by_pattern("cache:*", chunk_size=2)

    assert deleted == 7
    assert await redis.keys("cache:*") == []


async def test_delete_by_pattern_rejects_empty_pattern(redis: FakePrefixedRedis) -> None:
    with pytest.raises(ValueError, match="不能为空"):
        await redis.delete_by_pattern("")


# --- pub/sub ----------------------------------------------------------------


async def next_message(pubsub: PrefixedPubSub) -> dict[str, Any] | None:
    """等一条真正的消息，跳过订阅确认。拿不到就返回 None，由调用方断言。"""
    for _ in range(50):
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.01)
        if message is not None:
            return message
        await asyncio.sleep(0.01)
    return None


async def test_publish_and_subscribe_round_trip(redis: FakePrefixedRedis) -> None:
    pubsub = redis.pubsub()
    await pubsub.subscribe("news")

    await redis.publish("news", "hello")

    message = await next_message(pubsub)
    assert message is not None
    assert (message["channel"], message["data"]) == ("news", "hello")
    await pubsub.aclose()


async def test_channel_carries_the_global_prefix(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """订阅方用不带前缀的名字，实际订的是带前缀的频道。"""
    pubsub = redis.pubsub()
    await pubsub.subscribe("news")

    assert await raw.publish(f"{PREFIX}:news", "hello") == 1
    assert await raw.publish("news", "hello") == 0

    message = await next_message(pubsub)
    assert message is not None
    assert message["channel"] == "news"
    await pubsub.aclose()


async def test_another_prefix_does_not_receive_our_messages(server: FakeServer) -> None:
    """回归：两套部署共用一个 redis 时，频道不能串。

    频道和 keyspace 是两套命名空间，PUBLISH 又长得不像带 key 的命令，很容易漏掉前缀 ——
    漏掉的后果是另一套部署的实时推送会进本部署的 websocket 连接。
    """
    ours = FakePrefixedRedis(server=server, key_prefix="projA", decode_responses=True)
    theirs = FakePrefixedRedis(server=server, key_prefix="projB", decode_responses=True)
    pubsub = ours.pubsub()
    await pubsub.subscribe("global:websocket")

    assert await theirs.publish("global:websocket", "not for you") == 0

    assert await next_message(pubsub) is None
    await pubsub.aclose()
    await ours.aclose()
    await theirs.aclose()


async def test_pattern_subscription_reports_unprefixed_names(redis: FakePrefixedRedis) -> None:
    pubsub = redis.pubsub()
    await pubsub.psubscribe("news.*")

    await redis.publish("news.tech", "hello")

    message = await next_message(pubsub)
    assert message is not None
    assert (message["pattern"], message["channel"]) == ("news.*", "news.tech")
    await pubsub.aclose()


async def test_unsubscribing_forgets_the_channel(redis: FakePrefixedRedis) -> None:
    """回归：退订确认里的频道名要先去掉前缀才对得上账。

    对不上的话 self.channels 里会一直留着这个频道，断线重连后 redis-py 又把它订回来，
    而调用方已经不打算再收了。
    """
    pubsub = redis.pubsub()
    await pubsub.subscribe("news")

    await pubsub.unsubscribe("news")
    await next_message(pubsub)

    assert pubsub.channels == {}
    await pubsub.aclose()


async def test_empty_prefix_leaves_channels_alone(server: FakeServer) -> None:
    client = FakePrefixedRedis(server=server, key_prefix="", decode_responses=True)
    raw = FakeAsyncRedis(server=server, decode_responses=True)
    pubsub = client.pubsub()
    await pubsub.subscribe("news")

    assert await raw.publish("news", "hello") == 1

    await pubsub.aclose()
    await client.aclose()
    await raw.aclose()

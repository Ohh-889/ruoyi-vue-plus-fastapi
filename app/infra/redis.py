"""Redis 客户端：在 execute_command 一层统一给 key 加前缀。

思路对齐 Redisson 的 NameMapper（map 加前缀 / unmap 去前缀），但 redis-py 是命令式
API，key 散落在各命令的不同参数位置上，没有统一的 "name" 概念，所以需要 KEY_SPEC
显式登记每个命令的 key 位置。

未登记的命令一律抛 UnmappedCommandError，而不是原样放行——放行会把 key 静默写到没有
前缀的地方，等发现时数据已经脏了。报错很吵，但错在开发期，不会带到线上。

另外提供两个 redis-py 没有、但业务反复要写的能力：

- `set_json` / `get_json` / `get_model`：redis 只认 str/bytes/int，存结构化数据得自己
  序列化。这里**没有**做成 Redisson 那种全局 codec（所有 set/get 自动 JSON），因为那样
  每个值都变成 JSON 字符串，`INCR`、位操作、以及别的语言读同一个 redis 时都会别扭。
  显式调 `set_json` 能让"这个 key 存的是 JSON"在调用处就看得见。
- `delete_by_pattern`：按模式批量删。必须用 SCAN 分批 UNLINK，不能图省事用 KEYS + DEL，
  原因见该方法的 docstring。
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from redis.typing import EncodableT

from app.config import get_settings

# (start, stop, step)：对 execute_command 的 args 做切片，取出 key 所在的位置。
# args[0] 是命令名，所以下标从 1 开始；stop=None 表示一直到末尾。
KeySpec = tuple[int, int | None, int]

_ONE: KeySpec = (1, 2, 1)  # args[1]，单 key
_ALL: KeySpec = (1, None, 1)  # args[1:]，变长 key 列表
_PAIRS: KeySpec = (1, None, 2)  # args[1::2]，key value 交替
_TWO: KeySpec = (1, 3, 1)  # args[1:3]，源 key + 目标 key

_SINGLE_KEY_COMMANDS = """
    GET SET SETNX SETEX PSETEX GETSET GETDEL GETEX APPEND STRLEN
    INCR INCRBY INCRBYFLOAT DECR DECRBY
    EXPIRE PEXPIRE EXPIREAT PEXPIREAT TTL PTTL PERSIST TYPE DUMP
    SETRANGE GETRANGE SETBIT GETBIT BITCOUNT
    HGET HSET HSETNX HDEL HGETALL HKEYS HVALS HLEN HEXISTS HINCRBY HINCRBYFLOAT
    HMGET HMSET HRANDFIELD HSCAN
    SADD SREM SMEMBERS SISMEMBER SMISMEMBER SCARD SPOP SRANDMEMBER SSCAN
    ZADD ZREM ZSCORE ZMSCORE ZINCRBY ZCARD ZCOUNT ZRANGE ZREVRANGE ZRANGEBYSCORE
    ZREVRANGEBYSCORE ZRANK ZREVRANK ZPOPMIN ZPOPMAX ZREMRANGEBYRANK
    ZREMRANGEBYSCORE ZSCAN
    LPUSH LPUSHX RPUSH RPUSHX LPOP RPOP LLEN LRANGE LREM LSET LINDEX LTRIM LINSERT
    XADD XLEN XRANGE XREVRANGE XDEL XTRIM
    PFADD
"""
# 刻意没登记的：RANDOMKEY（返回值是 key，需要 unmap）、XREAD/XREADGROUP（key 在 STREAMS
# 之后，位置不固定）、ZUNIONSTORE/GEORADIUS 一类（key 数量由参数决定）。用到时会抛错，
# 那时再按它真实的 key 位置补进来。

_MULTI_KEY_COMMANDS = """
    DEL UNLINK EXISTS MGET TOUCH WATCH
    SINTER SUNION SDIFF SINTERCARD PFCOUNT
"""

# 不带 key 的命令：连接握手（AUTH/HELLO/SELECT）走的是 connection.send_command，
# 不经过这里，所以不必登记；这里只列业务代码会直接调到的。
_NO_KEY_COMMANDS = """
    PING ECHO INFO DBSIZE TIME LASTSAVE
    FLUSHDB FLUSHALL
    MULTI EXEC DISCARD UNWATCH
"""

# 多词命令，redis-py 会把 "SCRIPT LOAD" 这样整串作为 args[0] 传进来。
_NO_KEY_MULTIWORD = [
    "SCRIPT LOAD",
    "SCRIPT EXISTS",
    "SCRIPT FLUSH",
    "CLIENT SETINFO",
    "CLIENT GETNAME",
    "CLIENT SETNAME",
    "CLIENT ID",
    "CONFIG GET",
    "CONFIG SET",
    "COMMAND DOCS",
    "MEMORY USAGE",
]

KEY_SPEC: dict[str, KeySpec | None] = {
    **dict.fromkeys(_SINGLE_KEY_COMMANDS.split(), _ONE),
    **dict.fromkeys(_MULTI_KEY_COMMANDS.split(), _ALL),
    **dict.fromkeys(("MSET", "MSETNX"), _PAIRS),
    **dict.fromkeys(("RENAME", "RENAMENX", "SMOVE", "COPY", "LMOVE", "RPOPLPUSH"), _TWO),
    **dict.fromkeys(_NO_KEY_COMMANDS.split(), None),
    **dict.fromkeys(_NO_KEY_MULTIWORD, None),
}

# 返回值里带 key、需要 unmap 的命令。
_SCAN_COMMANDS = frozenset({"SCAN", "KEYS"})
# KEYS[] 由调用方显式传入，位置由 numkeys 决定。
_SCRIPT_COMMANDS = frozenset({"EVAL", "EVALSHA", "EVAL_RO", "EVALSHA_RO", "FCALL", "FCALL_RO"})

_MATCH_TOKENS = (b"MATCH", "MATCH")


def _json_default(value: Any) -> Any:
    """json.dumps 兜不住的类型在这里收敛。

    只收企业项目里真的会往缓存塞的那几种；遇到没覆盖的类型仍然抛 TypeError，
    不做 str(value) 兜底——那样存进去的是不可逆的字符串，取出来才发现已经晚了。
    """
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, Decimal):
        # 转 float 会丢精度，金额类字段必须用字符串
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, set | frozenset):
        return list(value)
    if isinstance(value, Enum):
        return value.value
    raise TypeError(f"{type(value).__name__} 无法序列化成 JSON，请先自行转换")


class UnmappedCommandError(NotImplementedError):
    """命令未在 KEY_SPEC 中登记 key 位置。"""

    def __init__(self, command: str) -> None:
        super().__init__(
            f"redis 命令 {command!r} 未在 KEY_SPEC 中登记 key 位置。"
            f"请在 app/infra/redis.py 补上它的 KeySpec——放行会导致 key 被静默写到"
            f"没有前缀的地方。"
        )


class _KeyPrefixMixin:
    """给命令参数里的 key 加前缀，给返回值里的 key 去前缀。

    Redis 与 Pipeline 的 execute_command 一个是 async 一个是 sync，所以真正的改写逻辑
    放在同步的 _map_args 里，由两个子类各自的 execute_command 调用。
    """

    _prefix: str = ""

    def _map(self, key: EncodableT) -> EncodableT:
        if isinstance(key, bytes):
            return self._prefix.encode() + key
        if isinstance(key, memoryview):
            return self._prefix.encode() + key.tobytes()
        return f"{self._prefix}{key}"

    def _unmap(self, key: Any) -> Any:
        prefix: Any = self._prefix.encode() if isinstance(key, bytes) else self._prefix
        if isinstance(key, str | bytes) and key.startswith(prefix):
            return key[len(prefix) :]
        return key

    def _map_args(self, args: tuple[Any, ...]) -> tuple[list[Any], bool]:
        """返回改写后的 args，以及返回值是否需要 unmap。"""
        command = str(args[0]).upper()
        pieces = list(args)

        if command in _SCAN_COMMANDS:
            self._map_scan(command, pieces)
            return pieces, True

        if command in _SCRIPT_COMMANDS:
            # EVAL script numkeys key... arg...
            numkeys = int(pieces[2])
            for i in range(3, 3 + numkeys):
                pieces[i] = self._map(pieces[i])
            return pieces, False

        if command not in KEY_SPEC:
            raise UnmappedCommandError(command)

        spec = KEY_SPEC[command]
        if spec is not None:
            start, stop, step = spec
            end = len(pieces) if stop is None else min(stop, len(pieces))
            for i in range(start, end, step):
                pieces[i] = self._map(pieces[i])
        return pieces, False

    def _map_scan(self, command: str, pieces: list[Any]) -> None:
        """KEYS 的 pattern 就是 args[1]；SCAN 的 pattern 藏在 MATCH 后面，没有就补一个。"""
        if command == "KEYS":
            pieces[1] = self._map(pieces[1])
            return
        for i, piece in enumerate(pieces):
            if piece in _MATCH_TOKENS:
                pieces[i + 1] = self._map(pieces[i + 1])
                return
        pieces.extend([b"MATCH", self._map("*")])

    def _unmap_result(self, command: str, result: Any) -> Any:
        if command == "KEYS":
            return [self._unmap(key) for key in result]
        cursor, keys = result
        return cursor, [self._unmap(key) for key in keys]


class PrefixedPipeline(_KeyPrefixMixin, Pipeline):
    """Pipeline 是独立的类，不会继承 Redis 上的改写，必须单独包一层。"""

    def execute_command(self, *args: Any, **kwargs: Any) -> Any:
        if not self._prefix:
            return super().execute_command(*args, **kwargs)
        command = str(args[0]).upper()
        if command in _SCAN_COMMANDS:
            # 结果要到 execute() 才拿得到，这里没法 unmap，与其返回带前缀的 key 让调用方
            # 误用，不如直接拦住。
            raise NotImplementedError(f"{command} 不支持在 pipeline 中使用，请直接在客户端上调用")
        pieces, _ = self._map_args(args)
        return super().execute_command(*pieces, **kwargs)


class PrefixedRedis(_KeyPrefixMixin, Redis):
    """key 自动带前缀的 Redis 客户端。

    >>> redis = PrefixedRedis.from_url("redis://localhost", key_prefix="skroc")
    >>> await redis.set("sess:abc", "v")   # 实际写入 skroc:sess:abc
    """

    def __init__(self, *args: Any, key_prefix: str = "", **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._prefix = f"{key_prefix.rstrip(':')}:" if key_prefix else ""

    @classmethod
    def from_url(cls, url: str, key_prefix: str = "", **kwargs: Any) -> PrefixedRedis:
        # 父类的 from_url 会把 **kwargs 原样转给 ConnectionPool，key_prefix 得先摘出来。
        client = super().from_url(url, **kwargs)
        client._prefix = f"{key_prefix.rstrip(':')}:" if key_prefix else ""
        return client

    async def execute_command(self, *args: Any, **options: Any) -> Any:
        if not self._prefix:
            return await super().execute_command(*args, **options)
        pieces, needs_unmap = self._map_args(args)
        result = await super().execute_command(*pieces, **options)
        if needs_unmap:
            return self._unmap_result(str(args[0]).upper(), result)
        return result

    def pipeline(self, transaction: bool = True, shard_hint: str | None = None) -> PrefixedPipeline:
        pipe = PrefixedPipeline(
            self.connection_pool, self.response_callbacks, transaction, shard_hint
        )
        pipe._prefix = self._prefix
        return pipe

    # --- JSON 存取 ---------------------------------------------------------

    async def set_json(
        self,
        key: str,
        value: Any,
        *,
        ex: int | timedelta | None = None,
        nx: bool = False,
        xx: bool = False,
        keepttl: bool = False,
    ) -> bool | None:
        """把对象序列化成 JSON 存进去。dict、list、pydantic 模型都可以。

        ensure_ascii=False 是为了中文按原样存，redis-cli 里能直接读懂；
        分隔符去掉空格是为了省内存，缓存的量大起来这点差别不小。
        """
        payload = json.dumps(
            value, ensure_ascii=False, separators=(",", ":"), default=_json_default
        )
        return await self.set(key, payload, ex=ex, nx=nx, xx=xx, keepttl=keepttl)

    async def get_json(self, key: str, default: Any = None) -> Any:
        """读回 set_json 存的值。key 不存在返回 default。

        注意：存进去的是 JSON null 时，取回来也是 None，和"key 不存在"分不出来。
        需要区分的场景请自己再查一次 exists，不要靠这个方法的返回值判断。
        """
        raw = await self.get(key)
        if raw is None:
            return default
        return json.loads(raw)

    async def get_model[M: BaseModel](self, key: str, model: type[M]) -> M | None:
        """读回来直接校验成 pydantic 模型，key 不存在返回 None。

        缓存里的数据可能是旧版本代码写的，过一遍模型校验能在读的时候就发现结构对不上，
        而不是等业务代码取字段时报 KeyError。
        """
        data = await self.get_json(key)
        if data is None:
            return None
        return model.model_validate(data)

    # --- 批量删除 -----------------------------------------------------------

    async def delete_by_pattern(self, pattern: str, *, chunk_size: int = 500) -> int:
        """按模式批量删 key，返回实际删除的数量。

        三个刻意的选择：

        - 用 SCAN 而不是 KEYS。KEYS 会一次遍历整个 keyspace 并阻塞 redis 单线程，
          key 上百万时能把整个服务卡住；SCAN 是分批游标，不阻塞。
        - 用 UNLINK 而不是 DEL。DEL 同步释放内存，删到大 key（几十万成员的 set）会卡；
          UNLINK 把回收交给后台线程。
        - **反复扫到一轮删不动为止，而不是单轮扫完就返回。** SCAN 只保证"全程存在的 key
          一定被返回"，而被我们删掉的 key 恰恰不满足这个条件——边删边扫时哈希表收缩重整，
          还没扫到的 key 会被跳过。实测 fakeredis 上单轮只能扫到 7 个中的 5 个（见回归
          测试 test_delete_by_pattern_spans_multiple_chunks）。代价是末尾多一轮空扫。

        pattern 走的是 scan_iter，所以会自动带上本客户端的前缀，扫不到别的项目的 key。
        SCAN 可能返回重复 key，但重复 UNLINK 同一个 key 第二次返回 0，计数不会虚高。
        """
        if not pattern:
            raise ValueError("pattern 不能为空——空模式会匹配到前缀下的全部 key")

        deleted = 0
        while True:
            pass_deleted = 0
            batch: list[str] = []
            async for key in self.scan_iter(match=pattern, count=chunk_size):
                batch.append(key)
                if len(batch) >= chunk_size:
                    pass_deleted += await self.unlink(*batch)
                    batch.clear()
            if batch:
                pass_deleted += await self.unlink(*batch)

            deleted += pass_deleted
            # 遍历时删除会改变 keyspace，单轮 SCAN 可能跳过 key；重复扫描到没有命中，
            # 才能在保持分批处理、内存有界的同时删干净。
            if pass_deleted == 0:
                return deleted


# --- 全局单例 ---------------------------------------------------------------
# 定时任务、CLI、消息消费者拿不到 Request，也就用不了 FastAPI 依赖，所以要有一条
# 不依赖请求上下文的入口。做成惰性而不是 import 时就建，是为了让测试能在第一次使用前
# 换掉它，也避免 import 阶段就产生副作用。
# from_url 只配置连接池，不会立刻连接，真正建连接是第一次执行命令时。

_client: PrefixedRedis | None = None


def get_redis_client() -> PrefixedRedis:
    global _client
    if _client is None:
        settings = get_settings()
        _client = PrefixedRedis.from_url(
            settings.redis_url,
            key_prefix=settings.redis_prefix,
            decode_responses=settings.redis_decode_responses,
        )
    return _client


def set_redis_client(client: PrefixedRedis | None) -> None:
    """测试用：替换单例。传 None 表示重置。"""
    global _client
    _client = client


async def close_redis_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None

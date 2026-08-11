"""Redis 客户端：在 execute_command 一层统一给 key 加前缀。

思路对齐 Redisson 的 NameMapper（map 加前缀 / unmap 去前缀），但 redis-py 是命令式
API，key 散落在各命令的不同参数位置上，没有统一的 "name" 概念，所以需要一张表显式登记
每个命令的 key 位置。那张表在 keyspec.py，这里只负责按它改写参数。

开了 TENANT_ENABLED 的话前缀里还有一段租户号，取自当前租户上下文，对齐 RuoYi 的
TenantKeyPrefixHandler。`global:` 开头的 key 不跟着租户走，判据见 GLOBAL_KEY_PREFIX。

另外提供两个 redis-py 没有、但业务反复要写的能力：

- `set_json` / `get_json` / `get_model`：redis 只认 str/bytes/int，存结构化数据得自己
  序列化。没有做成全局 codec（所有 set/get 自动 JSON），因为那样
  每个值都变成 JSON 字符串，`INCR`、位操作、以及别的语言读同一个 redis 时都会别扭。
  显式调 `set_json` 能让"这个 key 存的是 JSON"在调用处就看得见。
- `delete_by_pattern`：按模式批量删。必须用 SCAN 分批 UNLINK，不能图省事用 KEYS + DEL，
  原因见该方法的 docstring。

这几个类没有拆到各自的文件里：它们是同一个机制的几块（`PrefixedRedis` 直接构造
`PrefixedPipeline` 和 `PrefixedPubSub`，都共用 `_KeyPrefixMixin`），拆开只会让"key 怎么
加前缀"这一件事散在几个文件里，还要为循环 import 绕路。
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, cast

from pydantic import BaseModel
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline, PubSub
from redis.typing import EncodableT
from redis.utils import str_if_bytes

from app.config import get_settings
from app.core.tenant import get_current_tenant_id
from app.infra.redis.codec import json_default
from app.infra.redis.keyspec import (
    KEY_SPEC,
    MATCH_TOKENS,
    SCAN_COMMANDS,
    SCRIPT_COMMANDS,
    UnmappedCommandError,
)

# 不做租户隔离的 key 用它开头，对齐 RuoYi 的 GlobalConstants.GLOBAL_REDIS_KEY。
# 判据是这个 key 会不会在"还不知道租户是谁"的时候被读写：会话、验证码、登录失败计数都在
# 登录前就要用，跟着租户走会让登录后的管理接口找不到登录前写下的东西。
GLOBAL_KEY_PREFIX = "global:"


def _is_global(key: Any) -> bool:
    if isinstance(key, memoryview):
        key = key.tobytes()
    if isinstance(key, bytes):
        return key.startswith(GLOBAL_KEY_PREFIX.encode())
    return str(key).startswith(GLOBAL_KEY_PREFIX)


def _lstrip(key: Any, prefix: str) -> Any:
    if not prefix:
        return key
    marker: Any = prefix.encode() if isinstance(key, bytes) else prefix
    if isinstance(key, str | bytes) and key.startswith(marker):
        return key[len(marker) :]
    return key


class _KeyPrefixMixin:
    """给命令参数里的 key 加前缀，给返回值里的 key 去前缀。

    Redis 与 Pipeline 的 execute_command 一个是 async 一个是 sync，所以真正的改写逻辑
    放在同步的 _map_args 里，由两个子类各自的 execute_command 调用。
    """

    _prefix: str = ""
    _tenant_aware: bool = False

    def _full_prefix(self) -> str:
        """这次调用要加的前缀，多租户部署下带上租户段。

        对齐 RuoYi 的 TenantKeyPrefixHandler：没有租户上下文就退回只加项目前缀，登录、发码
        这些拿到身份之前的操作因此读写的是同一批 key。GLOBAL_KEY_PREFIX 开头的 key 一律不
        隔离，会话和验证码走这条路——它们在登录前写入、在登录后（强退、在线列表）被读到，
        跟着上下文变前缀就会读不到自己刚写的东西。
        """
        if not self._tenant_aware:
            return self._prefix
        tenant_id = get_current_tenant_id()
        if tenant_id is None:
            return self._prefix
        return f"{self._prefix}{tenant_id}:"

    def _map(self, key: EncodableT) -> EncodableT:
        prefix = self._prefix if _is_global(key) else self._full_prefix()
        if isinstance(key, bytes):
            return prefix.encode() + key
        if isinstance(key, memoryview):
            return prefix.encode() + key.tobytes()
        return f"{prefix}{key}"

    def _unmap(self, key: Any) -> Any:
        # 先剥项目前缀再剥租户段：SCAN 回来的 key 带着写进去时的那一层，而那一层未必是本次
        # 调用会加的（扫全局 key 时就不带租户段）。
        stripped = _lstrip(key, self._prefix)
        if not self._tenant_aware:
            return stripped
        tenant_id = get_current_tenant_id()
        if tenant_id is None or _is_global(stripped):
            return stripped
        return _lstrip(stripped, f"{tenant_id}:")

    def _map_args(self, args: tuple[Any, ...]) -> tuple[list[Any], bool]:
        """返回改写后的 args，以及返回值是否需要 unmap。"""
        command = str(args[0]).upper()
        pieces = list(args)

        if command in SCAN_COMMANDS:
            self._map_scan(command, pieces)
            return pieces, True

        if command in SCRIPT_COMMANDS:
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
            if piece in MATCH_TOKENS:
                pieces[i + 1] = self._map(pieces[i + 1])
                return
        pieces.extend([b"MATCH", self._map("*")])

    def _unmap_result(self, command: str, result: Any) -> Any:
        if command == "KEYS":
            return [self._unmap(key) for key in result]
        cursor, keys = result
        return cursor, [self._unmap(key) for key in keys]


# redis-py 自己的 AsyncManagementCommands 和 ModuleCommands 对 command_info 的定义就是冲突的，
# 凡是继承 Redis / Pipeline 的类都会被报一次，跟这里的前缀改写无关。
class PrefixedPipeline(_KeyPrefixMixin, Pipeline):  # type: ignore[misc]
    """Pipeline 是独立的类，不会继承 Redis 上的改写，必须单独包一层。"""

    def execute_command(self, *args: Any, **kwargs: Any) -> Any:
        if not self._prefix:
            return super().execute_command(*args, **kwargs)
        command = str(args[0]).upper()
        if command in SCAN_COMMANDS:
            # 结果要到 execute() 才拿得到，这里没法 unmap，与其返回带前缀的 key 让调用方
            # 误用，不如直接拦住。
            raise NotImplementedError(f"{command} 不支持在 pipeline 中使用，请直接在客户端上调用")
        pieces, _ = self._map_args(args)
        return super().execute_command(*pieces, **kwargs)


class PrefixedPubSub(_KeyPrefixMixin, PubSub):
    """PubSub 自己持有连接、自己发命令，不经过 Redis.execute_command，必须单独包一层。

    收到的消息要先把频道名还原成不带前缀的，再交给 redis-py 的原逻辑。除了让调用方看到
    自己订阅时用的那个名字，更要紧的是 redis-py 拿它在 `self.channels` 里查回调、在退订时
    销账：对不上会让退订销不掉，重连后又把已经退订的频道订回来。
    """

    async def execute_command(self, *args: Any) -> Any:
        if not self._prefix:
            return await super().execute_command(*args)
        pieces, _ = self._map_args(args)
        return await super().execute_command(*pieces)

    async def handle_message(self, response: Any, ignore_subscribe_messages: bool = False) -> Any:
        if self._prefix and isinstance(response, list) and len(response) >= 2:
            response = self._unmap_message(response)
        return await super().handle_message(response, ignore_subscribe_messages)

    def _unmap_message(self, response: list[Any]) -> list[Any]:
        message_type = str_if_bytes(response[0])
        if message_type == "pong":
            # pong 的第二个元素是 PING 带的那段 payload，不是频道名
            return response
        pieces = list(response)
        pieces[1] = self._unmap(pieces[1])
        if message_type == "pmessage":
            # pmessage 是 [类型, 匹配上的频道模式, 真实频道, 数据]，两个都要还原
            pieces[2] = self._unmap(pieces[2])
        return pieces


# command_info 的基类冲突同 PrefixedPipeline
class PrefixedRedis(_KeyPrefixMixin, Redis):  # type: ignore[misc]
    """key 自动带前缀的 Redis 客户端。

    >>> redis = PrefixedRedis.from_url("redis://localhost", key_prefix="skroc")
    >>> await redis.set("sess:abc", "v")   # 实际写入 skroc:sess:abc

    开了 tenant_aware 且当前租户是 000007 时，同一句写的是 skroc:000007:sess:abc；
    key 换成 global:sess:abc 则不带租户段。
    """

    def __init__(
        self, *args: Any, key_prefix: str = "", tenant_aware: bool = False, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self._prefix = f"{key_prefix.rstrip(':')}:" if key_prefix else ""
        self._tenant_aware = tenant_aware

    @classmethod
    def from_url(
        cls,
        url: str,
        single_connection_client: bool = False,
        auto_close_connection_pool: bool | None = None,
        *,
        key_prefix: str = "",
        tenant_aware: bool = False,
        **kwargs: Any,
    ) -> PrefixedRedis:
        # 父类的 from_url 会把 **kwargs 原样转给 ConnectionPool，key_prefix 和 tenant_aware
        # 得先摘出来。前两个位置参数照父类的形状接下再原样转回去，这个方法才替换得了父类的
        # 同名方法；auto_close_connection_pool 只在非 None 时才触发弃用警告，转 None 是安全的。
        # 父类内部用 cls(...) 构造，cls 就是这个类，所以拿到的确实是 PrefixedRedis。
        client = cast(
            "PrefixedRedis",
            super().from_url(url, single_connection_client, auto_close_connection_pool, **kwargs),
        )
        client._prefix = f"{key_prefix.rstrip(':')}:" if key_prefix else ""
        client._tenant_aware = tenant_aware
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
        pipe._tenant_aware = self._tenant_aware
        return pipe

    def pubsub(self, **kwargs: Any) -> PrefixedPubSub:
        pubsub = PrefixedPubSub(
            self.connection_pool, event_dispatcher=self._event_dispatcher, **kwargs
        )
        pubsub._prefix = self._prefix
        pubsub._tenant_aware = self._tenant_aware
        return pubsub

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
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=json_default)
        result = await self.set(key, payload, ex=ex, nx=nx, xx=xx, keepttl=keepttl)
        # 签名里的 str | bytes 是带 GET 时的旧值，这里不带 GET
        return cast("bool | None", result)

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
        - 反复扫到一轮删不动为止，而不是单轮扫完就返回。SCAN 只保证"全程存在的 key
          一定被返回"，而被我们删掉的 key 恰恰不满足这个条件：边删边扫时哈希表收缩重整，
          还没扫到的 key 会被跳过。实测 fakeredis 上单轮只能扫到 7 个中的 5 个（见回归
          测试 test_delete_by_pattern_spans_multiple_chunks）。代价是末尾多一轮空扫。

        pattern 走的是 scan_iter，所以会自动带上本客户端的前缀，扫不到别的项目的 key。
        SCAN 可能返回重复 key，但重复 UNLINK 同一个 key 第二次返回 0，计数不会虚高。
        """
        if not pattern:
            raise ValueError("pattern 不能为空，空模式会匹配到前缀下的全部 key")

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
            # 单租户部署不加租户段：所有数据都在默认租户下，加了只是让每个 key 长 7 个字节。
            tenant_aware=settings.tenant_enabled,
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

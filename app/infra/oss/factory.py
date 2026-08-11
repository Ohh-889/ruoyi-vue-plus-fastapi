"""按配置复用对象存储客户端。

对应 RuoYi 的 `OssFactory`。存在的理由是建客户端不便宜：要解析 endpoint、初始化签名器、
建连接池，每次上传都来一遍的话开销比上传本身还大。

缓存的 key 是**整份配置**，不是配置名。RuoYi 用配置名当 key，再额外维护一个"配置是不是
还一样"的比对；这里 `StorageConfig` 是 frozen dataclass，改了任何一个字段自然就是另一个
key，旧客户端不可能被误用。代价是改配置会留下一个用不到的旧客户端，由容量上限收走。

多租户下两家租户各配各的桶时，两份配置的字段不同，自然落到两个客户端上；配得一模一样时
共用一个 —— 那本来就是同一个桶。
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import structlog

from app.infra.oss.client import ObjectStorage, S3ObjectStorage
from app.infra.oss.config import StorageConfig

logger = structlog.get_logger(__name__)

# 最多同时留几个客户端。超了就关掉最早建的那个。
#
# 数字按"部署里有几套存储 × 几家租户"估：几套配置轮着用是常态，几十套不是。设上限是为了
# 让改配置留下的旧客户端有人收，不设的话进程活得越久，闲置连接池越多。
_MAX_CACHED_CLIENTS = 16

# 建一个客户端。抽成参数是为了测试能塞假的进来，顺便把缓存逻辑本身也测到。
Connector = Callable[[StorageConfig], Awaitable[ObjectStorage]]


async def _connect(config: StorageConfig) -> ObjectStorage:
    return await S3ObjectStorage.connect(config)


class StorageFactory:
    def __init__(
        self, *, connector: Connector = _connect, max_clients: int = _MAX_CACHED_CLIENTS
    ) -> None:
        self._connector = connector
        self._max_clients = max_clients
        # 插入有序，淘汰时取最早的那个
        self._clients: dict[StorageConfig, ObjectStorage] = {}
        self._lock = asyncio.Lock()

    async def storage_for(self, config: StorageConfig) -> ObjectStorage:
        """拿到这份配置对应的客户端，没有就建一个。

        建客户端要加锁：不加的话，同一份配置的两个并发上传会各建一个客户端，其中一个再也没人
        引用，连接池就这么漏掉了。

        但命中的请求不进锁。锁是全局一把、且跨着 `_connector` 那个 await 持有的，实测建一个
        客户端要 2.5ms、进程内第一个要 50ms（botocore 加载 S3 的接口描述）。整段包在锁里的话，
        A 租户初始化的这几十毫秒里，B 租户那个早就建好的客户端也拿不到。
        """
        # dict 读之间没有 await，别的协程插不进来，所以这条快路径不需要锁
        cached = self._clients.get(config)
        if cached is not None:
            return cached

        async with self._lock:
            # 等锁的这段时间里可能已经有人建好了
            cached = self._clients.get(config)
            if cached is not None:
                return cached

            storage = await self._connector(config)
            self._clients[config] = storage
            logger.info(
                "创建对象存储客户端", config_key=config.config_key, bucket=config.bucket_name
            )
            await self._evict_overflow()
            return storage

    async def aclose(self) -> None:
        """关掉全部客户端。由 lifespan 调。"""
        async with self._lock:
            clients = list(self._clients.values())
            self._clients.clear()
        for storage in clients:
            await storage.aclose()

    async def _evict_overflow(self) -> None:
        while len(self._clients) > self._max_clients:
            config, storage = next(iter(self._clients.items()))
            del self._clients[config]
            logger.info("淘汰对象存储客户端", config_key=config.config_key)
            await storage.aclose()


_factory: StorageFactory | None = None


def get_storage_factory() -> StorageFactory:
    # 惰性创建，让测试能在第一次使用前换掉它
    global _factory
    if _factory is None:
        _factory = StorageFactory()
    return _factory


def set_storage_factory(factory: StorageFactory | None) -> None:
    """换掉全局工厂，传 None 重置。给测试和脱离请求上下文的场景用。"""
    global _factory
    _factory = factory


async def close_storage_factory() -> None:
    """关掉全局工厂持有的连接。在 lifespan 里调。"""
    global _factory
    if _factory is not None:
        await _factory.aclose()
        _factory = None

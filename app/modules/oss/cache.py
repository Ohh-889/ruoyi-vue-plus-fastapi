"""把存储配置缓存进 redis。

口径和 RuoYi 的 `CacheNames.SYS_OSS_CONFIG` 一致：key 是配置名，值是那份配置。每次上传、
下载、列表都要拿配置去建客户端，每次查库不划算。另外单独缓存一个"哪条是默认配置"，对应
RuoYi 的 `OssConstant.DEFAULT_CONFIG_KEY`。

**AccessKey 和 SecretKey 会明文进 redis**（RuoYi 也是）。这意味着 redis 的访问权限等同于
对象存储的访问权限，部署时要按这个级别管：不要把它暴露到公网，不要和别的业务共用一个实例。

key 不带 `global:` 前缀，所以多租户部署下自动按租户隔离 —— 共用一个 key 会让 A 租户的文件
传进 B 租户的桶。

RuoYi 是启动时把整张表灌进缓存（`SysOssConfigServiceImpl.init`），这里改成读时回填：启动
顺序里少一个"数据库必须先连上"的依赖，而且新加的租户不用重启就生效。代价是每个配置第一次
用会多一次查库。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.infra.oss import AccessPolicy, StorageConfig
from app.infra.redis import PrefixedRedis
from app.modules.oss.constants import CACHE_NAMESPACE, CACHE_TTL, DEFAULT_CONFIG_CACHE_KEY


def _to_payload(config: StorageConfig) -> dict[str, Any]:
    return {
        "config_key": config.config_key,
        "endpoint": config.endpoint,
        "access_key": config.access_key,
        "secret_key": config.secret_key,
        "bucket_name": config.bucket_name,
        "prefix": config.prefix,
        "domain": config.domain,
        "region": config.region,
        "is_https": config.is_https,
        "access_policy": str(config.access_policy),
    }


def _from_payload(payload: Any) -> StorageConfig | None:
    """把缓存里的东西还原成配置。形状对不上就当没缓存过。

    对不上的正常来源是发版：这个版本给配置加了字段，而 redis 里还躺着上个版本写的 payload。
    当成未命中会重新查库回填，比抛异常好 —— 那会让整个上传功能在滚动发布期间挂掉。
    """
    if not isinstance(payload, dict):
        return None
    try:
        return StorageConfig(
            config_key=payload["config_key"],
            endpoint=payload["endpoint"],
            access_key=payload["access_key"],
            secret_key=payload["secret_key"],
            bucket_name=payload["bucket_name"],
            prefix=payload["prefix"],
            domain=payload["domain"],
            region=payload["region"],
            is_https=bool(payload["is_https"]),
            access_policy=AccessPolicy(payload["access_policy"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


class OssConfigCache:
    def __init__(self, redis: PrefixedRedis, *, ttl: timedelta = CACHE_TTL) -> None:
        self._redis = redis
        self._ttl = ttl

    async def get(self, config_key: str) -> StorageConfig | None:
        """读一份配置的缓存，没缓存过返回 None。

        不缓存"这个配置名不存在"：配置名来自 `sys_oss.service`，是我们自己写进去的，不像
        参数键名那样会被外部乱传，没有穿透的来源。
        """
        return _from_payload(await self._redis.get_json(self._key(config_key)))

    async def put(self, config: StorageConfig) -> None:
        await self._redis.set_json(self._key(config.config_key), _to_payload(config), ex=self._ttl)

    async def evict(self, *config_keys: str) -> None:
        """让几份配置的缓存立刻失效。改配置名时新旧两个 key 都要删。"""
        keys = [self._key(config_key) for config_key in config_keys]
        if keys:
            await self._redis.delete(*keys)

    async def get_default_key(self) -> str | None:
        """当前租户的默认配置名。没缓存过返回 None。"""
        payload = await self._redis.get_json(DEFAULT_CONFIG_CACHE_KEY)
        return payload if isinstance(payload, str) else None

    async def put_default_key(self, config_key: str) -> None:
        await self._redis.set_json(DEFAULT_CONFIG_CACHE_KEY, config_key, ex=self._ttl)

    async def evict_default_key(self) -> None:
        await self._redis.delete(DEFAULT_CONFIG_CACHE_KEY)

    async def clear(self) -> int:
        """清掉本租户的全部存储配置缓存，包括默认配置那一条。

        走 SCAN 逐批删，不用 KEYS：配置不多，但没理由为它在生产库上阻塞一次全量扫描。
        """
        return await self._redis.delete_by_pattern(f"{CACHE_NAMESPACE}:*")

    def _key(self, config_key: str) -> str:
        return f"{CACHE_NAMESPACE}:key:{config_key}"

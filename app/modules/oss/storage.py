"""按配置名拿到能用的对象存储客户端。

对应 RuoYi 的 `OssFactory`，但拆成了两半：这里负责"配置从哪来"（缓存 → 数据库 → 转成设施
认识的值对象），客户端本身的创建和复用在 `app/infra/oss/factory.py`。拆开是因为设施不该认识
数据库和租户，而"默认配置是哪条"是纯业务问题。

上传走 `default()`，下载和删除走 `of(记录里的 service)` —— 文件必须回到当初存它的那个桶，
默认配置后来改了也不影响历史文件。
"""

from __future__ import annotations

from app.infra.oss import AccessPolicy, ObjectStorage, StorageConfig, StorageFactory
from app.modules.oss.cache import OssConfigCache
from app.modules.oss.constants import HttpsFlag
from app.modules.oss.exceptions import DefaultOssConfigMissing, OssConfigNotFound
from app.modules.oss.models import OssConfig
from app.modules.oss.repository import OssConfigRepository


def to_storage_config(row: OssConfig) -> StorageConfig:
    """把库里那一行转成设施认识的值对象。

    `access_policy` 存了非法字符时按私有处理：私有是更严的那一档，猜错只会多签一次临时
    地址，反过来猜错就是把私有桶的文件按公开外链发出去。
    """
    try:
        policy = AccessPolicy(row.access_policy)
    except ValueError:
        policy = AccessPolicy.PRIVATE
    return StorageConfig(
        config_key=row.config_key,
        endpoint=row.endpoint,
        access_key=row.access_key,
        secret_key=row.secret_key,
        bucket_name=row.bucket_name,
        prefix=row.prefix,
        domain=row.domain,
        region=row.region,
        is_https=row.is_https == HttpsFlag.YES,
        access_policy=policy,
    )


class OssStorageResolver:
    def __init__(
        self,
        repository: OssConfigRepository,
        cache: OssConfigCache,
        factory: StorageFactory,
    ) -> None:
        self._repository = repository
        self._cache = cache
        self._factory = factory

    async def default(self) -> ObjectStorage:
        """当前租户的默认存储。上传走这条。"""
        config_key = await self._cache.get_default_key()
        if config_key is None:
            row = await self._repository.find_default()
            if row is None:
                raise DefaultOssConfigMissing
            await self._cache.put_default_key(row.config_key)
            await self._cache.put(to_storage_config(row))
            config_key = row.config_key
        return await self.of(config_key)

    async def of(self, config_key: str) -> ObjectStorage:
        """按配置名拿存储。下载和删除走这条，配置名取自文件记录的 `service`。"""
        return await self._factory.storage_for(await self.config_of(config_key))

    async def config_of(self, config_key: str) -> StorageConfig:
        """按配置名拿配置，命中缓存就不查库。"""
        cached = await self._cache.get(config_key)
        if cached is not None:
            return cached

        row = await self._repository.find_by_key(config_key)
        if row is None:
            raise OssConfigNotFound(config_key)

        config = to_storage_config(row)
        await self._cache.put(config)
        return config

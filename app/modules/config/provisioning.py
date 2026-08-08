"""参数配置模块对外的窄入口：把一家租户的参数补进别的租户。

两条路在用：开通新租户时给它灌一整套，以及 `GET /system/tenant/syncTenantConfig` 给存量租户
补上后来新增的那些。形状和 `app/modules/dict/provisioning.py` 一样，判重的键换成 `config_key`。

调用方认的是它自己声明的 Protocol（租户模块 `ports.py` 的 `TenantDataSeeding`）。
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import RedisDep, SessionDep
from app.core.tenant import tenant_scope
from app.modules.config.cache import ConfigCache
from app.modules.config.models import Config
from app.modules.config.repository import ConfigRepository


def _copy(source: Config) -> Config:
    """照着源租户那一行建新的。

    主键和审计列一个都不带过来：主键要重新自增，创建人/时间该记的是这次同步。`tenant_id`
    也不带，由调用方切好的上下文自动填。
    """
    return Config(
        config_name=source.config_name,
        config_key=source.config_key,
        config_value=source.config_value,
        config_type=source.config_type,
        remark=source.remark,
    )


class ConfigProvisioning:
    """把源租户的参数配置补进目标租户，已经有的不动。"""

    def __init__(
        self, session: AsyncSession, repository: ConfigRepository, cache: ConfigCache
    ) -> None:
        self._session = session
        self._repository = repository
        self._cache = cache

    async def copy_missing(
        self, *, source_tenant_id: str, target_tenant_ids: Collection[str]
    ) -> set[str]:
        """补齐，返回实际写过东西的租户编号。不提交。

        按 `config_key` 判重，所以一家租户把某个参数改成了自己的值，同步不会把它覆盖回默认
        值——那正是租户级参数存在的理由。只有源租户后来新增的键名才会进来。
        """
        if not target_tenant_ids:
            return set()

        source_rows = await self._repository.find_of_tenant(source_tenant_id)
        if not source_rows:
            return set()

        owned = await self._repository.keys_of_tenants(target_tenant_ids)

        touched: set[str] = set()
        for tenant_id in target_tenant_ids:
            missing = [_copy(row) for row in source_rows if row.config_key not in owned[tenant_id]]
            if not missing:
                continue

            # 切上下文只为了让 scoping 把 tenant_id 填成这一家。自己在实体上填的话，填错时
            # 是一条静默写进别人家的数据，而这样填错会当场撞出 CrossTenantWrite。
            with tenant_scope(tenant_id):
                await self._repository.add_all(missing)
                # 缓存清在提交之前：这一步失败不该把整个同步回滚掉，而清早了最坏结果只是
                # 下一次读多穿透一次库。
                await self._cache.clear()
            touched.add(tenant_id)

        return touched


def get_config_provisioning(session: SessionDep, redis: RedisDep) -> ConfigProvisioning:
    return ConfigProvisioning(session, ConfigRepository(session), ConfigCache(redis))


ConfigProvisioningDep = Annotated[ConfigProvisioning, Depends(get_config_provisioning)]

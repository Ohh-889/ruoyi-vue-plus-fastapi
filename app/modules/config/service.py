"""参数配置模块的用例入口。外部模块只调 `ConfigService`，不碰 models.py / repository.py /
cache.py。

`value_of` 是给代码用的那个读（初始密码、各种开关都从这里取），走缓存；其余都是参数管理页
在用，直接查库。

写入路径只让缓存失效，不把新值回填进去。回填要额外维护一条"写进缓存的和库里的一致"的路径，
而下一次读自己会把它建回来。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, iter_pages
from app.modules.config.cache import ConfigCache
from app.modules.config.constants import EXPORT_PAGE_SIZE, FLAG_TRUE, ConfigType
from app.modules.config.exceptions import (
    BuiltinConfigNotDeletable,
    ConfigKeyDuplicated,
    ConfigNotFound,
)
from app.modules.config.listing import ConfigCriteria
from app.modules.config.models import Config
from app.modules.config.repository import ConfigRepository


@dataclass(frozen=True, slots=True)
class ConfigDraft:
    """新增和修改共用的入参。默认值和建表时的默认值一致。"""

    config_name: str
    config_key: str
    config_value: str
    config_type: ConfigType = ConfigType.CUSTOM
    remark: str | None = None


@dataclass(frozen=True, slots=True)
class ConfigView:
    """一条参数的对外视图。"""

    id: int
    config_name: str
    config_key: str
    config_value: str
    config_type: str
    remark: str | None
    created_at: datetime | None


def _apply(config: Config, draft: ConfigDraft) -> Config:
    """把入参写到参数行上。新增和修改共用，漏字段的话两边会各漏各的。"""
    config.config_name = draft.config_name
    config.config_key = draft.config_key
    config.config_value = draft.config_value
    config.config_type = draft.config_type
    config.remark = draft.remark
    return config


def _view(config: Config) -> ConfigView:
    return ConfigView(
        id=config.id,
        config_name=config.config_name,
        config_key=config.config_key,
        config_value=config.config_value,
        config_type=config.config_type,
        remark=config.remark,
        created_at=config.created_at,
    )


class ConfigService:
    def __init__(
        self, session: AsyncSession, repository: ConfigRepository, cache: ConfigCache
    ) -> None:
        self._session = session
        self._repository = repository
        self._cache = cache

    async def list_configs(
        self, criteria: ConfigCriteria, page: PageWindow
    ) -> PageResult[ConfigView]:
        """分页查参数。"""
        result = await self._repository.page(criteria, page)
        return result.map(_view)

    def iter_export_pages(
        self, criteria: ConfigCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[ConfigView]]:
        """按页交出导出数据，整张表不同时进内存。"""
        return iter_pages(lambda window: self.list_configs(criteria, window), size=size)

    async def get(self, config_id: int) -> ConfigView:
        """按 id 取一条参数，没有就抛 `ConfigNotFound`。"""
        return _view(await self._require(config_id))

    async def value_of(self, config_key: str, *, default: str = "") -> str:
        """按键名取参数值，命中缓存就不查库。代码里读参数走这条。

        没配过的键名回 `default` 而不是抛 404，和 RuoYi 一致：调用方多半是 `if 值 == "true"`
        这类判断，为一个没配的开关抛异常会让整条业务路径挂在配置上。空串同样进缓存，
        见 `cache.py`——回落发生在缓存之后，缓存里存的始终是库里的样子。

        `default` 给的是环境变量里那份兜底值：接管一个已有的库、或者 `alembic stamp head`
        跳过了初始数据时，这张表里根本没有这个键名，而那时不该让注册开关和初始密码变成空的。

        **读的东西属于哪家租户，由调用时的租户上下文决定。** 登录之前的路径（注册）上下文
        还没设，查询一个租户条件都不补、缓存 key 也少一段租户号，读到的是随便哪家的那一行，
        调用方要自己用 `tenant_scope()` 圈出租户。
        """
        cached = await self._cache.get(config_key)
        if cached is not None:
            return cached or default

        config = await self._repository.find_by_key(config_key)
        value = config.config_value if config is not None else ""
        await self._cache.put(config_key, value)
        return value or default

    async def flag_of(self, config_key: str, *, default: bool) -> bool:
        """按键名取一个开关，没配过就用 `default`。

        只有 `"true"` 算开（大小写和两边空格不计），取值范围沿用参数备注里写的
        `true开启，false关闭`。填了别的词一律算关：管理页上把开关填成 `1` 的人想要的是"开"，
        但那时候整条业务路径已经按"关"跑了几天，不如让它一开始就关得明明白白。
        """
        value = await self.value_of(config_key)
        if not value:
            return default
        return value.strip().lower() == FLAG_TRUE

    async def create(self, draft: ConfigDraft) -> ConfigView:
        """新增参数。一次调用一个事务。"""
        await self._ensure_unique(draft.config_key, exclude_id=None)
        config = _apply(Config(), draft)

        await self._repository.add(config)
        await self._session.commit()
        # 回读一次才有 created_at：它是数据库的 CURRENT_TIMESTAMP，MySQL 又不支持
        # INSERT ... RETURNING，写完这一列在实例上仍是空的。不显式取，读它的时候会触发一次
        # 惰性加载，异步下直接抛 MissingGreenlet —— 而那时行已经提交了，客户端看到 500 但
        # 参数其实建成功了。
        await self._session.refresh(config)
        # 新键名之前可能已经被读过、缓存成空串了（代码先按键名读、管理员后补配置的顺序很常见）。
        await self._cache.evict(draft.config_key)
        return _view(config)

    async def update(self, config_id: int, draft: ConfigDraft) -> ConfigView:
        """修改参数。一次调用一个事务。

        先拿一份没进会话的副本去查重，过了再写回那一行：直接改实体的话，查重语句触发的
        autoflush 会先把改动刷进库，查重看到的就是改完之后的样子。
        """
        config = await self._require(config_id)
        previous = config.config_key
        await self._ensure_unique(draft.config_key, exclude_id=config_id)

        _apply(config, draft)
        await self._session.commit()
        # 改了键名的话新旧两个都失效：旧的指向已经不存在的参数，新的可能被缓存成过空串。
        await self._cache.evict(previous, draft.config_key)
        return _view(config)

    async def update_value(self, config_key: str, config_value: str) -> ConfigView:
        """按键名改参数值，对应 RuoYi 的 `PUT /updateByKey`。一次调用一个事务。

        只改键值，名称、是否内置和备注都不动。RuoYi 那条收的是整个 Bo（且不校验），于是一次
        "把开关打开"的调用能顺带把参数名称清空。键名找不到时 RuoYi 落到"操作失败"，这里抛
        404：调用方给的键名写错了，那是个错，不是一次成功的空操作。
        """
        config = await self._repository.find_by_key(config_key)
        if config is None:
            raise ConfigNotFound(config_key)

        config.config_value = config_value
        await self._session.commit()
        await self._cache.evict(config_key)
        return _view(config)

    async def delete(self, config_ids: Sequence[int]) -> None:
        """删一批参数。一次调用一个事务，有一条过不了就整批都不删。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的参数已经
        不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
        """
        configs = await self._repository.find_by_ids(config_ids)
        found = {config.id for config in configs}
        missing = [config_id for config_id in config_ids if config_id not in found]
        if missing:
            raise ConfigNotFound(missing[0])

        for config in configs:
            # 内置参数是代码按键名读的，删掉之后那段代码拿到的是"没配过"，而不是一个错。
            if config.config_type == ConfigType.BUILTIN:
                raise BuiltinConfigNotDeletable(config.config_key)

        await self._repository.delete_by_ids(config_ids)
        await self._session.commit()
        await self._cache.evict(*(config.config_key for config in configs))

    async def refresh_cache(self) -> None:
        """清掉本租户的全部参数缓存，对应 RuoYi 的 `DELETE /refreshCache`。

        正常路径下用不到它：每条写入都自己失效。留着是为了兜底——直接改库、或者失效那一步刚好
        撞上进程被杀时，运维需要一个不用重启就能纠正的开关。
        """
        await self._cache.clear()

    async def _require(self, config_id: int) -> Config:
        config = await self._repository.find_by_id(config_id)
        if config is None:
            raise ConfigNotFound(config_id)
        return config

    async def _ensure_unique(self, config_key: str, *, exclude_id: int | None) -> None:
        if await self._repository.exists_key(config_key=config_key, exclude_id=exclude_id):
            raise ConfigKeyDuplicated(config_key)

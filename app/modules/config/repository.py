"""参数配置表的持久化。

`sys_config` 没有软删除列（和 RuoYi 一致），所以这里的语句一个隐含条件都没有，看到什么就是
什么。租户条件是自动补的（`infra/db/scoping.py`），下面因此看不到 tenant_id。

默认按主键升序，和 RuoYi 的 `orderByAsc(SysConfig::getConfigId)` 一致。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortItem
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.config.listing import ConfigCriteria
from app.modules.config.models import Config

_SORT_COLUMNS = {
    "configId": Config.id,
    "configName": Config.config_name,
    "configKey": Config.config_key,
    "configType": Config.config_type,
    "createTime": Config.created_at,
}


def _filtered(criteria: ConfigCriteria) -> Select[tuple[Config]]:
    """把筛选条件拼成 where。空串当成没填（和 RuoYi 的 `isNotBlank` 一致）。"""
    stmt = select(Config)
    if criteria.config_name:
        stmt = stmt.where(Config.config_name.contains(criteria.config_name, autoescape=True))
    if criteria.config_key:
        stmt = stmt.where(Config.config_key.contains(criteria.config_key, autoescape=True))
    if criteria.config_type is not None:
        stmt = stmt.where(Config.config_type == criteria.config_type)
    # RuoYi 只有开始、结束时间同时存在时才拼 between。
    if criteria.created_from is not None and criteria.created_to is not None:
        stmt = stmt.where(Config.created_at.between(criteria.created_from, criteria.created_to))
    return stmt


def _ordered(stmt: Select[tuple[Config]], sort: tuple[SortItem, ...]) -> Select[tuple[Config]]:
    """按前端要求排序，没要求就按主键。"""
    return apply_sort(stmt, sort, columns=_SORT_COLUMNS, tiebreak_field="configId")


class ConfigRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, config_id: int) -> Config | None:
        """按主键取整行，找不到返回 None。别的租户的 id 同样取不到，条件补在这上面。"""
        return await self._session.get(Config, config_id)

    async def find_by_ids(self, config_ids: Collection[int]) -> list[Config]:
        """按一串 id 取整行。删除用例要靠它算出哪些 id 根本不存在。"""
        if not config_ids:
            return []
        stmt = select(Config).where(Config.id.in_(config_ids)).order_by(Config.id)
        return list((await self._session.scalars(stmt)).all())

    async def find_by_key(self, config_key: str) -> Config | None:
        """按键名取整行。键名在租户内唯一，靠表上的唯一约束保证这里最多一行。"""
        stmt = select(Config).where(Config.config_key == config_key)
        return (await self._session.scalars(stmt)).one_or_none()

    async def page(self, criteria: ConfigCriteria, window: PageWindow) -> PageResult[Config]:
        """按条件分页查参数。"""
        return await paginate_scalars(
            self._session, _ordered(_filtered(criteria), criteria.sort), window
        )

    async def exists_key(self, *, config_key: str, exclude_id: int | None) -> bool:
        """这个键名是不是已经被别人占了。`exclude_id` 是当前正在改的那一行。"""
        stmt = select(Config.id).where(Config.config_key == config_key)
        if exclude_id is not None:
            stmt = stmt.where(Config.id != exclude_id)
        return await self._session.scalar(select(exists(stmt))) or False

    async def add(self, config: Config) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(config)
        await self._session.flush()

    async def add_all(self, configs: Collection[Config]) -> None:
        """一次写进去一批，不提交。租户同步一次要灌几十行，一行一条 INSERT 太亏。"""
        if not configs:
            return
        self._session.add_all(configs)
        await self._session.flush()

    async def find_of_tenant(self, tenant_id: str) -> list[Config]:
        """指定租户的全部参数，按主键排。**显式跨租户**，不受当前上下文影响。

        租户同步要读默认租户那一套当模板，而那时上下文已经切到目标租户了，自动补的条件正好
        是反的。所以这里关掉自动过滤，自己写 tenant_id。
        """
        stmt = (
            select(Config)
            .where(Config.tenant_id == tenant_id)
            .order_by(Config.id)
            .execution_options(skip_tenant_filter=True)
        )
        return list((await self._session.scalars(stmt)).all())

    async def keys_of_tenants(self, tenant_ids: Collection[str]) -> dict[str, set[str]]:
        """这些租户各自已经有哪些键名。**显式跨租户**，理由同上。

        一次问清楚所有目标租户，而不是每家一条查询：同步一次要过几十家租户，那样是几十个
        往返，而这张表整体也就几百行。
        """
        if not tenant_ids:
            return {}
        stmt = (
            select(Config.tenant_id, Config.config_key)
            .where(Config.tenant_id.in_(tenant_ids))
            .execution_options(skip_tenant_filter=True)
        )
        owned: dict[str, set[str]] = {tenant_id: set() for tenant_id in tenant_ids}
        for tenant_id, config_key in await self._session.execute(stmt):
            owned[tenant_id].add(config_key)
        return owned

    async def delete_by_ids(self, config_ids: Collection[int]) -> None:
        """物理删除，不提交。参数表没有软删除列，和 RuoYi 一致。"""
        if not config_ids:
            return
        await self._session.execute(delete(Config).where(Config.id.in_(config_ids)))

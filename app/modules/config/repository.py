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

    async def delete_by_ids(self, config_ids: Collection[int]) -> None:
        """物理删除，不提交。参数表没有软删除列，和 RuoYi 一致。"""
        if not config_ids:
            return
        await self._session.execute(delete(Config).where(Config.id.in_(config_ids)))

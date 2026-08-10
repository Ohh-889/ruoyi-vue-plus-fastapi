"""两张表的持久化。

都没有软删除列（和 RuoYi 一致），所以下面的语句一个隐含条件都没有，看到什么就是什么。
租户条件是自动补的（`infra/db/scoping.py`），因此这里看不到 tenant_id。

默认按主键升序，和 RuoYi 的 `orderByAsc(SysOss::getOssId)` 一致。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortItem
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.oss.constants import ConfigStatus
from app.modules.oss.listing import OssConfigCriteria, OssCriteria
from app.modules.oss.models import Oss, OssConfig

_OSS_SORT_COLUMNS = {
    "ossId": Oss.id,
    "fileName": Oss.file_name,
    "originalName": Oss.original_name,
    "fileSuffix": Oss.file_suffix,
    "service": Oss.service,
    "createTime": Oss.created_at,
}

_CONFIG_SORT_COLUMNS = {
    "ossConfigId": OssConfig.id,
    "configKey": OssConfig.config_key,
    "bucketName": OssConfig.bucket_name,
    "status": OssConfig.status,
    "createTime": OssConfig.created_at,
}


def _filtered_oss(criteria: OssCriteria) -> Select[tuple[Oss]]:
    """把筛选条件拼成 where。空串当成没填（和 RuoYi 的 `isNotBlank` 一致）。"""
    stmt = select(Oss)
    if criteria.file_name:
        stmt = stmt.where(Oss.file_name.contains(criteria.file_name, autoescape=True))
    if criteria.original_name:
        stmt = stmt.where(Oss.original_name.contains(criteria.original_name, autoescape=True))
    if criteria.file_suffix:
        stmt = stmt.where(Oss.file_suffix == criteria.file_suffix)
    if criteria.url:
        stmt = stmt.where(Oss.url == criteria.url)
    if criteria.service:
        stmt = stmt.where(Oss.service == criteria.service)
    if criteria.create_by is not None:
        stmt = stmt.where(Oss.create_by == criteria.create_by)
    # RuoYi 只有开始、结束时间同时存在时才拼 between。
    if criteria.created_from is not None and criteria.created_to is not None:
        stmt = stmt.where(Oss.created_at.between(criteria.created_from, criteria.created_to))
    return stmt


def _ordered_oss(stmt: Select[tuple[Oss]], sort: tuple[SortItem, ...]) -> Select[tuple[Oss]]:
    """按前端要求排序，没要求就按主键。"""
    return apply_sort(stmt, sort, columns=_OSS_SORT_COLUMNS, tiebreak_field="ossId")


def _filtered_config(criteria: OssConfigCriteria) -> Select[tuple[OssConfig]]:
    stmt = select(OssConfig)
    if criteria.config_key:
        stmt = stmt.where(OssConfig.config_key == criteria.config_key)
    if criteria.bucket_name:
        stmt = stmt.where(OssConfig.bucket_name.contains(criteria.bucket_name, autoescape=True))
    if criteria.status is not None:
        stmt = stmt.where(OssConfig.status == criteria.status)
    return stmt


def _ordered_config(
    stmt: Select[tuple[OssConfig]], sort: tuple[SortItem, ...]
) -> Select[tuple[OssConfig]]:
    return apply_sort(stmt, sort, columns=_CONFIG_SORT_COLUMNS, tiebreak_field="ossConfigId")


class OssRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, oss_id: int) -> Oss | None:
        """按主键取整行，找不到返回 None。别的租户的 id 同样取不到，条件补在这上面。"""
        return await self._session.get(Oss, oss_id)

    async def find_by_ids(self, oss_ids: Collection[int]) -> list[Oss]:
        """按一串 id 取整行，按 id 升序。"""
        if not oss_ids:
            return []
        stmt = select(Oss).where(Oss.id.in_(oss_ids)).order_by(Oss.id)
        return list((await self._session.scalars(stmt)).all())

    async def page(self, criteria: OssCriteria, window: PageWindow) -> PageResult[Oss]:
        """按条件分页查文件。"""
        return await paginate_scalars(
            self._session, _ordered_oss(_filtered_oss(criteria), criteria.sort), window
        )

    async def add(self, oss: Oss) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(oss)
        await self._session.flush()

    async def delete_by_ids(self, oss_ids: Collection[int]) -> None:
        """物理删除，不提交。这张表没有软删除列，和 RuoYi 一致。"""
        if not oss_ids:
            return
        await self._session.execute(delete(Oss).where(Oss.id.in_(oss_ids)))


class OssConfigRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, config_id: int) -> OssConfig | None:
        return await self._session.get(OssConfig, config_id)

    async def find_by_ids(self, config_ids: Collection[int]) -> list[OssConfig]:
        if not config_ids:
            return []
        stmt = select(OssConfig).where(OssConfig.id.in_(config_ids)).order_by(OssConfig.id)
        return list((await self._session.scalars(stmt)).all())

    async def find_by_key(self, config_key: str) -> OssConfig | None:
        """按配置名取整行。配置名在租户内唯一，靠表上的唯一约束保证这里最多一行。"""
        stmt = select(OssConfig).where(OssConfig.config_key == config_key)
        return (await self._session.scalars(stmt)).one_or_none()

    async def find_default(self) -> OssConfig | None:
        """当前租户被标成默认的那条配置。

        按主键排序取第一条：唯一性靠 `mark_default` 那条 UPDATE 保证，但直接改库的人绕得过去，
        真有两条时至少每次取到的是同一条，而不是随查询计划变。
        """
        stmt = (
            select(OssConfig)
            .where(OssConfig.status == ConfigStatus.DEFAULT)
            .order_by(OssConfig.id)
            .limit(1)
        )
        return (await self._session.scalars(stmt)).one_or_none()

    async def page(self, criteria: OssConfigCriteria, window: PageWindow) -> PageResult[OssConfig]:
        return await paginate_scalars(
            self._session, _ordered_config(_filtered_config(criteria), criteria.sort), window
        )

    async def exists_key(self, *, config_key: str, exclude_id: int | None) -> bool:
        """这个配置名是不是已经被别人占了。`exclude_id` 是当前正在改的那一行。"""
        stmt = select(OssConfig.id).where(OssConfig.config_key == config_key)
        if exclude_id is not None:
            stmt = stmt.where(OssConfig.id != exclude_id)
        return await self._session.scalar(select(exists(stmt))) or False

    async def add(self, config: OssConfig) -> None:
        self._session.add(config)
        await self._session.flush()

    async def mark_default(self, config_id: int) -> None:
        """把这一条设成默认，其余全部置成非默认。不提交。

        先全量置一遍再置一条，和 RuoYi 一致。分两条语句是因为"取消旧的"和"设置新的"要么
        一起生效要么都不生效 —— 中间失败会留下一个没有默认配置的租户，那时所有上传都会报
        "没有可用的存储配置"。调用方必须把这两步放在同一个事务里。

        `synchronize_session=False`：这个会话里可能已经加载过这些行，不同步的话它们身上的
        status 还是旧值。调用方拿的是自己刚查出来的那一行，随后会重新读，所以不需要同步；
        开着反而要多一次查询把受影响的主键捞回来。
        """
        await self._session.execute(
            update(OssConfig)
            .where(OssConfig.status == ConfigStatus.DEFAULT)
            .values(status=ConfigStatus.SPARE)
            .execution_options(synchronize_session=False)
        )
        await self._session.execute(
            update(OssConfig)
            .where(OssConfig.id == config_id)
            .values(status=ConfigStatus.DEFAULT)
            .execution_options(synchronize_session=False)
        )

    async def delete_by_ids(self, config_ids: Collection[int]) -> None:
        if not config_ids:
            return
        await self._session.execute(delete(OssConfig).where(OssConfig.id.in_(config_ids)))

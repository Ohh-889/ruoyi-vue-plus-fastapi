"""字典两张表的持久化。

两张表都没有软删除列（和 RuoYi 一致），所以这里的语句一个隐含条件都没有，看到什么就是什么。
租户条件是自动补的（`infra/db/scoping.py`），下面因此看不到 tenant_id。

字典类型默认按主键升序，字典数据默认按 `dict_sort` 再按主键，和 RuoYi 的 `orderByAsc` 一致。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortItem
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.dict.listing import DictDataCriteria, DictTypeCriteria
from app.modules.dict.models import DictData, DictType

_TYPE_SORT_COLUMNS = {
    "dictId": DictType.id,
    "dictName": DictType.dict_name,
    "dictType": DictType.dict_type,
    "createTime": DictType.created_at,
}

_DATA_SORT_COLUMNS = {
    "dictCode": DictData.id,
    "dictSort": DictData.dict_sort,
    "dictLabel": DictData.dict_label,
    "dictValue": DictData.dict_value,
    "dictType": DictData.dict_type,
    "createTime": DictData.created_at,
}


def _filtered_types(criteria: DictTypeCriteria) -> Select[tuple[DictType]]:
    """把字典类型的筛选条件拼成 where。空串当成没填（和 RuoYi 的 `isNotBlank` 一致）。"""
    stmt = select(DictType)
    if criteria.dict_name:
        stmt = stmt.where(DictType.dict_name.contains(criteria.dict_name, autoescape=True))
    if criteria.dict_type:
        stmt = stmt.where(DictType.dict_type.contains(criteria.dict_type, autoescape=True))
    # RuoYi 只有开始、结束时间同时存在时才拼 between。
    if criteria.created_from is not None and criteria.created_to is not None:
        stmt = stmt.where(DictType.created_at.between(criteria.created_from, criteria.created_to))
    return stmt


def _ordered_types(
    stmt: Select[tuple[DictType]], sort: tuple[SortItem, ...]
) -> Select[tuple[DictType]]:
    """按前端要求排序，没要求就按主键。"""
    return apply_sort(stmt, sort, columns=_TYPE_SORT_COLUMNS, tiebreak_field="dictId")


def _filtered_data(criteria: DictDataCriteria) -> Select[tuple[DictData]]:
    """把字典数据的筛选条件拼成 where。"""
    stmt = select(DictData)
    if criteria.dict_type:
        stmt = stmt.where(DictData.dict_type == criteria.dict_type)
    if criteria.dict_label:
        stmt = stmt.where(DictData.dict_label.contains(criteria.dict_label, autoescape=True))
    if criteria.dict_sort is not None:
        stmt = stmt.where(DictData.dict_sort == criteria.dict_sort)
    return stmt


def _ordered_data(
    stmt: Select[tuple[DictData]], sort: tuple[SortItem, ...]
) -> Select[tuple[DictData]]:
    """默认按配置的显示顺序，主键兜底由 `apply_sort` 补：dict_sort 允许重复。"""
    return apply_sort(
        stmt,
        sort,
        columns=_DATA_SORT_COLUMNS,
        tiebreak_field="dictCode",
        default=(DictData.dict_sort,),
    )


class DictTypeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, dict_id: int) -> DictType | None:
        """按主键取整行，找不到返回 None。别的租户的 id 同样取不到，条件补在这上面。"""
        return await self._session.get(DictType, dict_id)

    async def find_by_ids(self, dict_ids: Collection[int]) -> list[DictType]:
        """按一串 id 取整行。删除用例要靠它算出哪些 id 根本不存在。"""
        if not dict_ids:
            return []
        stmt = select(DictType).where(DictType.id.in_(dict_ids)).order_by(DictType.id)
        return list((await self._session.scalars(stmt)).all())

    async def find_all(self) -> list[DictType]:
        """本租户的全部字典类型，给下拉框用。类型是配置数据，量级是几十条。"""
        return list((await self._session.scalars(select(DictType).order_by(DictType.id))).all())

    async def page(self, criteria: DictTypeCriteria, window: PageWindow) -> PageResult[DictType]:
        return await paginate_scalars(
            self._session, _ordered_types(_filtered_types(criteria), criteria.sort), window
        )

    async def exists_type(self, *, dict_type: str, exclude_id: int | None) -> bool:
        """这个字典类型是不是已经被别人占了。`exclude_id` 是当前正在改的那一行。"""
        stmt = select(DictType.id).where(DictType.dict_type == dict_type)
        if exclude_id is not None:
            stmt = stmt.where(DictType.id != exclude_id)
        return await self._session.scalar(select(exists(stmt))) or False

    async def add(self, dict_type: DictType) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(dict_type)
        await self._session.flush()

    async def add_all(self, dict_types: Collection[DictType]) -> None:
        """一次写进去一批，不提交。租户同步一次要灌几十行，一行一条 INSERT 太亏。"""
        if not dict_types:
            return
        self._session.add_all(dict_types)
        await self._session.flush()

    async def find_of_tenant(self, tenant_id: str) -> list[DictType]:
        """指定租户的全部字典类型，按主键排。**显式跨租户**，不受当前上下文影响。

        租户同步要读默认租户那一套当模板，而那时上下文已经切到目标租户了，自动补的条件正好
        是反的。所以这里关掉自动过滤，自己写 tenant_id。
        """
        stmt = (
            select(DictType)
            .where(DictType.tenant_id == tenant_id)
            .order_by(DictType.id)
            .execution_options(skip_tenant_filter=True)
        )
        return list((await self._session.scalars(stmt)).all())

    async def types_of_tenants(self, tenant_ids: Collection[str]) -> dict[str, set[str]]:
        """这些租户各自已经有哪些字典类型。**显式跨租户**，理由同上。

        一次问清楚所有目标租户，而不是每家一条查询：同步一次要过几十家租户，那样是几十个
        往返，而这张表整体也就几百行。
        """
        if not tenant_ids:
            return {}
        stmt = (
            select(DictType.tenant_id, DictType.dict_type)
            .where(DictType.tenant_id.in_(tenant_ids))
            .execution_options(skip_tenant_filter=True)
        )
        owned: dict[str, set[str]] = {tenant_id: set() for tenant_id in tenant_ids}
        for tenant_id, dict_type in await self._session.execute(stmt):
            owned[tenant_id].add(dict_type)
        return owned

    async def delete_by_ids(self, dict_ids: Collection[int]) -> None:
        """物理删除，不提交。字典类型表没有软删除列，和 RuoYi 一致。"""
        if not dict_ids:
            return
        await self._session.execute(delete(DictType).where(DictType.id.in_(dict_ids)))


class DictDataRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, dict_code: int) -> DictData | None:
        return await self._session.get(DictData, dict_code)

    async def find_by_ids(self, dict_codes: Collection[int]) -> list[DictData]:
        if not dict_codes:
            return []
        stmt = select(DictData).where(DictData.id.in_(dict_codes)).order_by(DictData.id)
        return list((await self._session.scalars(stmt)).all())

    async def find_by_type(self, dict_type: str) -> list[DictData]:
        """一个类型下的全部字典数据，按显示顺序。前端每开一个页面就调一次，走 dict_type 索引。"""
        stmt = (
            select(DictData)
            .where(DictData.dict_type == dict_type)
            .order_by(DictData.dict_sort, DictData.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def page(self, criteria: DictDataCriteria, window: PageWindow) -> PageResult[DictData]:
        return await paginate_scalars(
            self._session, _ordered_data(_filtered_data(criteria), criteria.sort), window
        )

    async def exists_value(
        self, *, dict_type: str, dict_value: str, exclude_id: int | None
    ) -> bool:
        """同一个类型下这个键值是不是已经有了。`exclude_id` 是当前正在改的那一行。"""
        stmt = select(DictData.id).where(
            DictData.dict_type == dict_type, DictData.dict_value == dict_value
        )
        if exclude_id is not None:
            stmt = stmt.where(DictData.id != exclude_id)
        return await self._session.scalar(select(exists(stmt))) or False

    async def exists_type(self, dict_type: str) -> bool:
        """这个类型下还有没有字典数据。删字典类型前要问它。"""
        stmt = select(DictData.id).where(DictData.dict_type == dict_type)
        return await self._session.scalar(select(exists(stmt))) or False

    async def add(self, data: DictData) -> None:
        self._session.add(data)
        await self._session.flush()

    async def add_all(self, rows: Collection[DictData]) -> None:
        """一次写进去一批，不提交。"""
        if not rows:
            return
        self._session.add_all(rows)
        await self._session.flush()

    async def find_of_tenant(self, tenant_id: str) -> list[DictData]:
        """指定租户的全部字典数据，按显示顺序。**显式跨租户**，不受当前上下文影响。

        理由和 `DictTypeRepository.find_of_tenant` 一样：同步时上下文已经是目标租户，
        自动补的条件正好是反的。
        """
        stmt = (
            select(DictData)
            .where(DictData.tenant_id == tenant_id)
            .order_by(DictData.dict_sort, DictData.id)
            .execution_options(skip_tenant_filter=True)
        )
        return list((await self._session.scalars(stmt)).all())

    async def entries_of_tenants(
        self, tenant_ids: Collection[str]
    ) -> dict[str, set[tuple[str, str]]]:
        """这些租户各自已经有哪些 (字典类型, 键值)。**显式跨租户**，理由同上。

        判重看的是键值不是标签：同一项被部署方改过文案时，标签对不上而键值一样，按标签判会
        再插一条重复的选项进去。
        """
        if not tenant_ids:
            return {}
        stmt = (
            select(DictData.tenant_id, DictData.dict_type, DictData.dict_value)
            .where(DictData.tenant_id.in_(tenant_ids))
            .execution_options(skip_tenant_filter=True)
        )
        owned: dict[str, set[tuple[str, str]]] = {tenant_id: set() for tenant_id in tenant_ids}
        for tenant_id, dict_type, dict_value in await self._session.execute(stmt):
            owned[tenant_id].add((dict_type, dict_value))
        return owned

    async def rename_type(self, *, old: str, new: str) -> None:
        """字典类型改名时把数据行上的冗余列一起改掉，不提交。

        两张表靠 `dict_type` 这个字符串关联，漏了这一步的话原来的字典数据会连同类型一起消失
        在前端的下拉框里——行还在库里，但再没有类型能匹配到它们。
        """
        await self._session.execute(
            update(DictData).where(DictData.dict_type == old).values(dict_type=new)
        )

    async def delete_by_ids(self, dict_codes: Collection[int]) -> None:
        if not dict_codes:
            return
        await self._session.execute(delete(DictData).where(DictData.id.in_(dict_codes)))

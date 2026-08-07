"""字典模块的用例入口。外部模块只调这两个类，不碰 models.py / repository.py / cache.py。

分两个类是因为对外确实是两组接口（字典类型、字典数据），但它们共享同一份缓存，写入路径都要
负责失效——所以两个类都拿着 `DictCache`。

`DictDataService.data_of_type` 是前端最常打的那个读，走缓存；其余都是字典管理页在用，直接查库。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow
from app.modules.dict.cache import DictCache
from app.modules.dict.constants import EXPORT_PAGE_SIZE, YesNo
from app.modules.dict.exceptions import (
    DictDataNotFound,
    DictTypeDuplicated,
    DictTypeInUse,
    DictTypeNotFound,
    DictValueDuplicated,
)
from app.modules.dict.listing import DictDataCriteria, DictTypeCriteria
from app.modules.dict.models import DictData, DictType
from app.modules.dict.repository import DictDataRepository, DictTypeRepository


@dataclass(frozen=True, slots=True)
class DictTypeDraft:
    """新增和修改字典类型共用的入参。"""

    dict_name: str
    dict_type: str
    remark: str | None = None


@dataclass(frozen=True, slots=True)
class DictTypeView:
    """一个字典类型的对外视图。"""

    id: int
    dict_name: str
    dict_type: str
    remark: str | None
    created_at: datetime | None


@dataclass(frozen=True, slots=True)
class DictDataDraft:
    """新增和修改字典数据共用的入参。默认值和建表时的默认值一致。"""

    dict_type: str
    dict_label: str
    dict_value: str
    dict_sort: int = 0
    css_class: str | None = None
    list_class: str | None = None
    is_default: YesNo = YesNo.NO
    remark: str | None = None


@dataclass(frozen=True, slots=True)
class DictDataView:
    """一条字典数据的对外视图。"""

    id: int
    dict_sort: int
    dict_label: str
    dict_value: str
    dict_type: str
    css_class: str | None
    list_class: str | None
    is_default: str
    remark: str | None
    created_at: datetime | None


def _apply_type(row: DictType, draft: DictTypeDraft) -> DictType:
    """把入参写到字典类型行上。新增和修改共用，漏字段的话两边会各漏各的。"""
    row.dict_name = draft.dict_name
    row.dict_type = draft.dict_type
    row.remark = draft.remark
    return row


def _type_view(row: DictType) -> DictTypeView:
    return DictTypeView(
        id=row.id,
        dict_name=row.dict_name,
        dict_type=row.dict_type,
        remark=row.remark,
        created_at=row.created_at,
    )


def _apply_data(row: DictData, draft: DictDataDraft) -> DictData:
    """把入参写到字典数据行上。新增和修改共用。"""
    row.dict_type = draft.dict_type
    row.dict_label = draft.dict_label
    row.dict_value = draft.dict_value
    row.dict_sort = draft.dict_sort
    row.css_class = draft.css_class
    row.list_class = draft.list_class
    row.is_default = draft.is_default
    row.remark = draft.remark
    return row


def _data_view(row: DictData) -> DictDataView:
    return DictDataView(
        id=row.id,
        dict_sort=row.dict_sort,
        dict_label=row.dict_label,
        dict_value=row.dict_value,
        dict_type=row.dict_type,
        css_class=row.css_class,
        list_class=row.list_class,
        is_default=row.is_default,
        remark=row.remark,
        created_at=row.created_at,
    )


def _encode(view: DictDataView) -> dict[str, Any]:
    """字典数据进缓存的形状。字段名和这里的视图一致，不跟着 v1 契约走。"""
    return {
        "id": view.id,
        "dictSort": view.dict_sort,
        "dictLabel": view.dict_label,
        "dictValue": view.dict_value,
        "dictType": view.dict_type,
        "cssClass": view.css_class,
        "listClass": view.list_class,
        "isDefault": view.is_default,
        "remark": view.remark,
        "createTime": view.created_at.isoformat() if view.created_at is not None else None,
    }


def _decode(payload: dict[str, Any]) -> DictDataView:
    created_at = payload["createTime"]
    return DictDataView(
        id=payload["id"],
        dict_sort=payload["dictSort"],
        dict_label=payload["dictLabel"],
        dict_value=payload["dictValue"],
        dict_type=payload["dictType"],
        css_class=payload["cssClass"],
        list_class=payload["listClass"],
        is_default=payload["isDefault"],
        remark=payload["remark"],
        created_at=datetime.fromisoformat(created_at) if created_at is not None else None,
    )


class DictTypeService:
    def __init__(
        self,
        session: AsyncSession,
        types: DictTypeRepository,
        data: DictDataRepository,
        cache: DictCache,
    ) -> None:
        self._session = session
        self._types = types
        self._data = data
        self._cache = cache

    async def list_types(
        self, criteria: DictTypeCriteria, page: PageWindow
    ) -> PageResult[DictTypeView]:
        result = await self._types.page(criteria, page)
        return result.map(_type_view)

    async def iter_export_pages(
        self, criteria: DictTypeCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[DictTypeView]]:
        """按页交出导出数据，整张表不同时进内存。

        用 offset 翻页，所以导出期间有人新增或删除字典类型时，页边界上可能重复或漏掉一行。换成
        按 id 游标能避免，但那样就不支持按任意列排序了，而导出要跟着列表页的排序走。
        """
        current = 1
        while True:
            result = await self.list_types(criteria, PageWindow(current, size))
            if not result.records:
                return
            yield result.records
            if current * size >= result.total:
                return
            current += 1

    async def all_types(self) -> list[DictTypeView]:
        """字典类型下拉框，对应 RuoYi 的 `/optionselect`。类型是配置数据，不分页。"""
        return [_type_view(row) for row in await self._types.find_all()]

    async def get_type(self, dict_id: int) -> DictTypeView:
        """按 id 取一个字典类型，没有就抛 `DictTypeNotFound`。"""
        return _type_view(await self._require(dict_id))

    async def create_type(self, draft: DictTypeDraft) -> DictTypeView:
        """新增字典类型。一次调用一个事务。"""
        row = _apply_type(DictType(), draft)
        await self._ensure_unique(draft.dict_type, exclude_id=None)

        await self._types.add(row)
        await self._session.commit()
        # 回读一次才有 created_at：它是数据库的 CURRENT_TIMESTAMP，MySQL 又不支持
        # INSERT ... RETURNING，写完这一列在实例上仍是空的。不显式取，读它的时候会触发一次
        # 惰性加载，异步下直接抛 MissingGreenlet —— 而那时行已经提交了，客户端看到 500 但
        # 字典类型其实建成功了。
        await self._session.refresh(row)
        # 新类型下还没有数据，但可能有人已经把这个类型名缓存成空列表了（前端先写死类型名、
        # 后台再建的顺序很常见）。
        await self._cache.evict(draft.dict_type)
        return _type_view(row)

    async def update_type(self, dict_id: int, draft: DictTypeDraft) -> DictTypeView:
        """修改字典类型。一次调用一个事务。

        改了类型名要把字典数据上那一列跟着改：两张表靠这个字符串关联，不改的话原来的数据会连同
        类型一起从前端消失——行还在库里，但再没有类型能匹配到它们。

        先拿一份没进会话的副本去查重，过了再写回那一行：直接改实体的话，查重语句触发的
        autoflush 会先把改动刷进库，查重看到的就是改完之后的样子。
        """
        row = await self._require(dict_id)
        previous = row.dict_type
        await self._ensure_unique(draft.dict_type, exclude_id=dict_id)

        if previous != draft.dict_type:
            await self._data.rename_type(old=previous, new=draft.dict_type)
        _apply_type(row, draft)
        await self._session.commit()
        # 改名之后新旧两个 key 都失效：旧的指向已经搬走的数据，新的可能被缓存成过空列表。
        await self._cache.evict(previous, draft.dict_type)
        return _type_view(row)

    async def delete_types(self, dict_ids: Sequence[int]) -> None:
        """删一批字典类型。一次调用一个事务，有一条过不了就整批都不删。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的类型已经
        不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
        """
        rows = await self._types.find_by_ids(dict_ids)
        found = {row.id for row in rows}
        missing = [dict_id for dict_id in dict_ids if dict_id not in found]
        if missing:
            raise DictTypeNotFound(missing[0])

        for row in rows:
            # 类型下还有数据时不让删，和 RuoYi 一致：连着删会留下一批谁也查不到的孤儿行。
            if await self._data.exists_type(row.dict_type):
                raise DictTypeInUse(row.dict_type, row.dict_name)

        await self._types.delete_by_ids(dict_ids)
        await self._session.commit()
        await self._cache.evict(*(row.dict_type for row in rows))

    async def refresh_cache(self) -> None:
        """清掉本租户的全部字典缓存，对应 RuoYi 的 `DELETE /refreshCache`。

        正常路径下用不到它：每条写入都自己失效。留着是为了兜底——直接改库、或者失效那一步刚好
        撞上进程被杀时，运维需要一个不用重启就能纠正的开关。
        """
        await self._cache.clear()

    async def _require(self, dict_id: int) -> DictType:
        row = await self._types.find_by_id(dict_id)
        if row is None:
            raise DictTypeNotFound(dict_id)
        return row

    async def _ensure_unique(self, dict_type: str, *, exclude_id: int | None) -> None:
        if await self._types.exists_type(dict_type=dict_type, exclude_id=exclude_id):
            raise DictTypeDuplicated(dict_type)


class DictDataService:
    def __init__(
        self,
        session: AsyncSession,
        data: DictDataRepository,
        types: DictTypeRepository,
        cache: DictCache,
    ) -> None:
        self._session = session
        self._data = data
        self._types = types
        self._cache = cache

    async def list_data(
        self, criteria: DictDataCriteria, page: PageWindow
    ) -> PageResult[DictDataView]:
        result = await self._data.page(criteria, page)
        return result.map(_data_view)

    async def iter_export_pages(
        self, criteria: DictDataCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[DictDataView]]:
        """按页交出导出数据，整张表不同时进内存。翻页口径同 `DictTypeService.iter_export_pages`。"""
        current = 1
        while True:
            result = await self.list_data(criteria, PageWindow(current, size))
            if not result.records:
                return
            yield result.records
            if current * size >= result.total:
                return
            current += 1

    async def data_of_type(self, dict_type: str) -> list[DictDataView]:
        """按类型取字典数据，前端下拉框和表格回显都走这里。命中缓存就不查库。

        没有这个类型时回空列表，不抛 404，和 RuoYi 一致：前端拿它渲染下拉框，一个还没配数据的
        类型不该让整个页面报错。空列表同样进缓存，见 `cache.py`。

        缓存里的结构对不上时当没缓存过：那是旧版本代码写进去的，库里的数据其实是好的，为它回
        500 没有道理。
        """
        cached = await self._cache.get(dict_type)
        if cached is not None:
            try:
                return [_decode(row) for row in cached]
            except (KeyError, TypeError, ValueError):
                await self._cache.evict(dict_type)

        views = [_data_view(row) for row in await self._data.find_by_type(dict_type)]
        await self._cache.put(dict_type, [_encode(view) for view in views])
        return views

    async def get_data(self, dict_code: int) -> DictDataView:
        """按 id 取一条字典数据，没有就抛 `DictDataNotFound`。"""
        return _data_view(await self._require(dict_code))

    async def create_data(self, draft: DictDataDraft) -> DictDataView:
        """新增字典数据。一次调用一个事务。"""
        await self._ensure_type_exists(draft.dict_type)
        await self._ensure_unique(draft.dict_type, draft.dict_value, exclude_id=None)
        row = _apply_data(DictData(), draft)

        await self._data.add(row)
        await self._session.commit()
        # 回读一次才有 created_at，理由同 DictTypeService.create_type
        await self._session.refresh(row)
        await self._cache.evict(draft.dict_type)
        return _data_view(row)

    async def update_data(self, dict_code: int, draft: DictDataDraft) -> DictDataView:
        """修改字典数据。一次调用一个事务。

        允许把一条数据挪到别的字典类型下（RuoYi 也允许），所以下面两个类型的缓存都要失效。
        """
        row = await self._require(dict_code)
        previous = row.dict_type
        await self._ensure_type_exists(draft.dict_type)
        await self._ensure_unique(draft.dict_type, draft.dict_value, exclude_id=dict_code)

        _apply_data(row, draft)
        await self._session.commit()
        await self._cache.evict(previous, draft.dict_type)
        return _data_view(row)

    async def delete_data(self, dict_codes: Sequence[int]) -> None:
        """删一批字典数据。一次调用一个事务，有一条不存在就整批都不删（理由同字典类型）。"""
        rows = await self._data.find_by_ids(dict_codes)
        found = {row.id for row in rows}
        missing = [dict_code for dict_code in dict_codes if dict_code not in found]
        if missing:
            raise DictDataNotFound(missing[0])

        await self._data.delete_by_ids(dict_codes)
        await self._session.commit()
        await self._cache.evict(*{row.dict_type for row in rows})

    async def _require(self, dict_code: int) -> DictData:
        row = await self._data.find_by_id(dict_code)
        if row is None:
            raise DictDataNotFound(dict_code)
        return row

    async def _ensure_type_exists(self, dict_type: str) -> None:
        """字典数据必须挂在一个建过的类型下。

        RuoYi 不做这一步，`dictType` 打错一个字母照样存得进去，然后那条数据谁也查不到：前端按
        类型取匹配不上，字典管理页按类型筛也筛不出来，只有直接翻库才发现得了。
        """
        if not await self._types.exists_type(dict_type=dict_type, exclude_id=None):
            raise DictTypeNotFound(dict_type)

    async def _ensure_unique(
        self, dict_type: str, dict_value: str, *, exclude_id: int | None
    ) -> None:
        if await self._data.exists_value(
            dict_type=dict_type, dict_value=dict_value, exclude_id=exclude_id
        ):
            raise DictValueDuplicated(dict_type, dict_value)

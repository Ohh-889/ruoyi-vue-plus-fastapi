"""字典模块对外的窄入口：把一家租户的字典补进别的租户。

两条路在用：开通新租户时给它灌一整套（新租户什么都没有，补齐就等于全量复制），以及
`GET /system/tenant/syncTenantDict` 给存量租户补上后来新增的那些。

单独一个文件，没有并进 `service.py`：那两个 service 是给字典管理页用的，一次只动一行、
只在当前租户里；这里是跨租户的批量补齐，两件事的查询条件正好相反。

调用方认的是它自己声明的 Protocol（租户模块 `ports.py` 的 `TenantDataSeeding`）。
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import RedisDep, SessionDep
from app.core.tenant import tenant_scope
from app.modules.dict.cache import DictCache
from app.modules.dict.models import DictData, DictType
from app.modules.dict.repository import DictDataRepository, DictTypeRepository


def _copy_type(source: DictType) -> DictType:
    """照着源租户那一行建新的。

    主键和审计列一个都不带过来：主键要重新自增，创建人/时间该记的是这次同步，不是源租户当初
    是谁建的。`tenant_id` 也不带，由调用方切好的上下文自动填。
    """
    return DictType(
        dict_name=source.dict_name,
        dict_type=source.dict_type,
        remark=source.remark,
    )


def _copy_data(source: DictData) -> DictData:
    return DictData(
        dict_sort=source.dict_sort,
        dict_label=source.dict_label,
        dict_value=source.dict_value,
        dict_type=source.dict_type,
        css_class=source.css_class,
        list_class=source.list_class,
        is_default=source.is_default,
        remark=source.remark,
    )


class DictProvisioning:
    """把源租户的字典补进目标租户，已经有的不动。"""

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

    async def copy_missing(
        self, *, source_tenant_id: str, target_tenant_ids: Collection[str]
    ) -> set[str]:
        """补齐，返回实际写过东西的租户编号。不提交。

        判重的粒度：字典类型按 `dict_type`，字典数据按 (`dict_type`, `dict_value`)。所以一家
        租户改过某一项的标签、或者删掉了其中一个选项，同步不会把它改回去也不会把删掉的那项
        补回来——只有源租户后来新增的才会进来。这是 RuoYi 的语义，也是这条接口该有的样子：
        它是"补齐"，不是"覆盖成和默认租户一样"。
        """
        if not target_tenant_ids:
            return set()

        source_types = await self._types.find_of_tenant(source_tenant_id)
        source_data = await self._data.find_of_tenant(source_tenant_id)
        if not source_types and not source_data:
            return set()

        owned_types = await self._types.types_of_tenants(target_tenant_ids)
        owned_entries = await self._data.entries_of_tenants(target_tenant_ids)

        touched: set[str] = set()
        for tenant_id in target_tenant_ids:
            missing_types = [
                _copy_type(row)
                for row in source_types
                if row.dict_type not in owned_types[tenant_id]
            ]
            missing_data = [
                _copy_data(row)
                for row in source_data
                if (row.dict_type, row.dict_value) not in owned_entries[tenant_id]
            ]
            if not missing_types and not missing_data:
                continue

            # 切上下文只为了让 scoping 把 tenant_id 填成这一家。自己在实体上填的话，填错时
            # 是一条静默写进别人家的数据，而这样填错会当场撞出 CrossTenantWrite。
            with tenant_scope(tenant_id):
                await self._types.add_all(missing_types)
                await self._data.add_all(missing_data)
                # 缓存清在提交之前：这一步失败不该把整个同步回滚掉，而清早了最坏结果只是
                # 下一次读多穿透一次库。
                await self._cache.clear()
            touched.add(tenant_id)

        return touched


def get_dict_provisioning(session: SessionDep, redis: RedisDep) -> DictProvisioning:
    return DictProvisioning(
        session,
        DictTypeRepository(session),
        DictDataRepository(session),
        DictCache(redis),
    )


DictProvisioningDep = Annotated[DictProvisioning, Depends(get_dict_provisioning)]

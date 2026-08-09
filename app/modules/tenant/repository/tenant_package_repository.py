"""`sys_tenant_package` 的持久化。

列表默认按主键升序，和 RuoYi 的 `orderByAsc(SysTenantPackage::getPackageId)` 一致。

这张表的主键列叫 `package_id`，模型上映射成 `id`。写查询用 `TenantPackage.id`，只有迁移和
原生 SQL 里才会出现列名本身。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortItem
from app.infra.db.mixins import DelFlag
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.tenant.listing import TenantPackageCriteria
from app.modules.tenant.models import TenantPackage
from app.shared.enums import Status

_SORT_COLUMNS = {
    "packageId": TenantPackage.id,
    "packageName": TenantPackage.package_name,
    "status": TenantPackage.status,
    "createTime": TenantPackage.created_at,
}

# 套餐列表能按哪些字段排。接口层拿它卡入参，传别的名字直接 422。
TENANT_PACKAGE_SORTABLE_FIELDS = frozenset(_SORT_COLUMNS)


def _filtered(criteria: TenantPackageCriteria) -> Select[tuple[TenantPackage]]:
    """把筛选条件拼成 where。空串当成没填（和 RuoYi 的 `isNotBlank` 一致）。"""
    stmt = select(TenantPackage).where(TenantPackage.del_flag == DelFlag.EXISTS)
    if criteria.package_name:
        stmt = stmt.where(
            TenantPackage.package_name.contains(criteria.package_name, autoescape=True)
        )
    if criteria.status is not None:
        stmt = stmt.where(TenantPackage.status == criteria.status)
    if criteria.created_from is not None and criteria.created_to is not None:
        stmt = stmt.where(
            TenantPackage.created_at.between(criteria.created_from, criteria.created_to)
        )
    return stmt


def _ordered(
    stmt: Select[tuple[TenantPackage]], sort: tuple[SortItem, ...]
) -> Select[tuple[TenantPackage]]:
    """按前端要求排序，没要求就按主键。"""
    return apply_sort(stmt, sort, columns=_SORT_COLUMNS, tiebreak_field="packageId")


class TenantPackageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, package_id: int) -> TenantPackage | None:
        """按主键取整行，找不到或已软删除返回 None。"""
        stmt = select(TenantPackage).where(
            TenantPackage.id == package_id,
            TenantPackage.del_flag == DelFlag.EXISTS,
        )
        return await self._session.scalar(stmt)

    async def find_by_ids(self, package_ids: Collection[int]) -> list[TenantPackage]:
        """按一串主键取整行。删除用例要靠它算出哪些 id 根本不存在。"""
        if not package_ids:
            return []
        stmt = (
            select(TenantPackage)
            .where(TenantPackage.id.in_(package_ids), TenantPackage.del_flag == DelFlag.EXISTS)
            .order_by(TenantPackage.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def list_enabled(self) -> list[TenantPackage]:
        """状态正常、没被删掉的套餐，按主键排。新增租户时那个下拉框只能选这些。

        不分页：套餐数是"这个部署卖几档"，和菜单表一个量级。停用的不给出去——它们存在的意义
        就是不让人再往上挂新租户。
        """
        stmt = (
            select(TenantPackage)
            .where(
                TenantPackage.del_flag == DelFlag.EXISTS,
                TenantPackage.status == Status.NORMAL,
            )
            .order_by(TenantPackage.id)
        )
        return list(await self._session.scalars(stmt))

    async def page(
        self, criteria: TenantPackageCriteria, window: PageWindow
    ) -> PageResult[TenantPackage]:
        """按条件分页查套餐。"""
        return await paginate_scalars(
            self._session, _ordered(_filtered(criteria), criteria.sort), window
        )

    async def exists_package_name(self, *, package_name: str, exclude_id: int | None) -> bool:
        """套餐名称有没有被占。改自己的时候要把自己排除掉。

        软删掉的套餐不算占用：名称不像租户编号那样会让新旧数据串在一起，删了就该腾出来。
        """
        conditions = [
            TenantPackage.package_name == package_name,
            TenantPackage.del_flag == DelFlag.EXISTS,
        ]
        if exclude_id is not None:
            conditions.append(TenantPackage.id != exclude_id)
        return bool(await self._session.scalar(select(exists().where(*conditions))))

    async def add(self, package: TenantPackage) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(package)
        await self._session.flush()

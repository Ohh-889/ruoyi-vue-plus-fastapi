"""`sys_tenant` 的持久化。

列表默认按主键升序，和 RuoYi 的 `orderByAsc(SysTenant::getId)` 一致。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortItem
from app.infra.db.mixins import DelFlag
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.tenant.listing import TenantCriteria
from app.modules.tenant.models import Tenant
from app.shared.enums import Status

_SORT_COLUMNS = {
    "id": Tenant.id,
    "tenantId": Tenant.tenant_id,
    "contactUserName": Tenant.contact_user_name,
    "contactPhone": Tenant.contact_phone,
    "companyName": Tenant.company_name,
    "licenseNumber": Tenant.license_number,
    "domain": Tenant.domain,
    "packageId": Tenant.package_id,
    "expireTime": Tenant.expire_time,
    "accountCount": Tenant.account_count,
    "status": Tenant.status,
    "createTime": Tenant.created_at,
}

# 租户列表能按哪些字段排。接口层拿它卡入参，传别的名字直接 422。
TENANT_SORTABLE_FIELDS = frozenset(_SORT_COLUMNS)


def _filtered(criteria: TenantCriteria) -> Select[tuple[Tenant]]:
    """把筛选条件拼成 where。空串当成没填（和 RuoYi 的 `isNotBlank` 一致）。"""
    stmt = select(Tenant).where(Tenant.del_flag == DelFlag.EXISTS)
    if criteria.tenant_id:
        stmt = stmt.where(Tenant.tenant_id == criteria.tenant_id)
    if criteria.contact_user_name:
        stmt = stmt.where(
            Tenant.contact_user_name.contains(criteria.contact_user_name, autoescape=True)
        )
    if criteria.contact_phone:
        stmt = stmt.where(Tenant.contact_phone == criteria.contact_phone)
    if criteria.company_name:
        stmt = stmt.where(Tenant.company_name.contains(criteria.company_name, autoescape=True))
    if criteria.license_number:
        stmt = stmt.where(Tenant.license_number == criteria.license_number)
    if criteria.address:
        stmt = stmt.where(Tenant.address == criteria.address)
    if criteria.intro:
        stmt = stmt.where(Tenant.intro == criteria.intro)
    if criteria.domain:
        stmt = stmt.where(Tenant.domain.contains(criteria.domain, autoescape=True))
    if criteria.package_id is not None:
        stmt = stmt.where(Tenant.package_id == criteria.package_id)
    if criteria.account_count is not None:
        stmt = stmt.where(Tenant.account_count == criteria.account_count)
    if criteria.status is not None:
        stmt = stmt.where(Tenant.status == criteria.status)
    # RuoYi 只有开始、结束时间同时存在时才拼 between。
    if criteria.created_from is not None and criteria.created_to is not None:
        stmt = stmt.where(Tenant.created_at.between(criteria.created_from, criteria.created_to))
    return stmt


def _ordered(stmt: Select[tuple[Tenant]], sort: tuple[SortItem, ...]) -> Select[tuple[Tenant]]:
    """按前端要求排序，没要求就按主键。"""
    return apply_sort(stmt, sort, columns=_SORT_COLUMNS, tiebreak_field="id")


class TenantRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_tenant_id(self, tenant_id: str) -> Tenant | None:
        """按租户编号查，找不到返回 None。

        查的是 tenant_id 列（别的表用来标记归属的那个编号），不是主键 id。
        """
        stmt = select(Tenant).where(
            Tenant.tenant_id == tenant_id,
            Tenant.del_flag == DelFlag.EXISTS,
        )
        return await self._session.scalar(stmt)

    async def find_by_id(self, record_id: int) -> Tenant | None:
        """按主键取整行，找不到或已软删除返回 None。"""
        stmt = select(Tenant).where(Tenant.id == record_id, Tenant.del_flag == DelFlag.EXISTS)
        return await self._session.scalar(stmt)

    async def find_by_ids(self, record_ids: Collection[int]) -> list[Tenant]:
        """按一串主键取整行。删除用例要靠它算出哪些 id 根本不存在。"""
        if not record_ids:
            return []
        stmt = (
            select(Tenant)
            .where(Tenant.id.in_(record_ids), Tenant.del_flag == DelFlag.EXISTS)
            .order_by(Tenant.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def list_all(self) -> list[Tenant]:
        """所有没被删掉的租户，按主键排。

        不分页：这张表的行数是"这个部署有几家企业"，量级和菜单表一样，登录页要的就是全量。
        按主键排是为了每次调用的顺序一致，否则下拉框的排列会随执行计划变。
        """
        stmt = select(Tenant).where(Tenant.del_flag == DelFlag.EXISTS).order_by(Tenant.id)
        return list(await self._session.scalars(stmt))

    async def page(self, criteria: TenantCriteria, window: PageWindow) -> PageResult[Tenant]:
        """按条件分页查租户。"""
        return await paginate_scalars(
            self._session, _ordered(_filtered(criteria), criteria.sort), window
        )

    async def exists_company_name(self, *, company_name: str, exclude_id: int | None) -> bool:
        """企业名称有没有被占。改自己的时候要把自己排除掉。

        RuoYi 排除的是租户编号那一列，等价于排除自己这一行，但新增时它拿到的编号是 null，
        条件被整条跳过——这里按主键排除，新增时传 None 就是不排除，语义直白一些。
        """
        conditions = [Tenant.company_name == company_name, Tenant.del_flag == DelFlag.EXISTS]
        if exclude_id is not None:
            conditions.append(Tenant.id != exclude_id)
        return bool(await self._session.scalar(select(exists().where(*conditions))))

    async def package_ids_in_use(self, package_ids: Collection[int]) -> set[int]:
        """这几个套餐里，哪些还挂着租户。删套餐前要问一次。

        回的是具体哪几个而不是一个布尔：一次删五个被拦下来时，操作者得知道是哪一个还有人用，
        否则只能一个一个试。

        只看没被软删的租户：删掉的那家已经没人登得进去，再拦着不让删套餐没有意义。RuoYi 的
        逻辑删除会自动补同一个条件。
        """
        if not package_ids:
            return set()
        stmt = (
            select(Tenant.package_id)
            .where(
                Tenant.package_id.in_(package_ids),
                Tenant.del_flag == DelFlag.EXISTS,
            )
            .distinct()
        )
        # IN 条件天然排除了 NULL，这里的 if 只是把类型收成 set[int]
        return {package_id for package_id in await self._session.scalars(stmt) if package_id}

    async def all_tenant_ids(self) -> set[str]:
        """已经用过的租户编号，**连软删除的也算**。

        生成新编号时要避开它们：编号一辈子不许复用，删掉的租户名下的数据还躺在库里带着那个
        编号，复用等于让新租户第一次查询就读到上一个租户的全部数据。
        """
        stmt = select(Tenant.tenant_id)
        return set(await self._session.scalars(stmt))

    async def enabled_tenant_ids(self) -> list[str]:
        """状态正常、没被删掉的租户编号，按主键排。字典和参数同步只往这些租户里写。"""
        stmt = (
            select(Tenant.tenant_id)
            .where(Tenant.del_flag == DelFlag.EXISTS, Tenant.status == Status.NORMAL)
            .order_by(Tenant.id)
        )
        return list(await self._session.scalars(stmt))

    async def add(self, tenant: Tenant) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(tenant)
        await self._session.flush()

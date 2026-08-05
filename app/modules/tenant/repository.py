"""租户表和租户套餐表的持久化。

`sys_tenant` / `sys_tenant_package` 自己不带隔离列，查询条件只有软删除那一条。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.mixins import DelFlag
from app.modules.tenant.models import Tenant, TenantPackage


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

    async def find_package_by_id(self, package_id: int) -> TenantPackage | None:
        """按主键取租户套餐，找不到或已软删除返回 None。"""
        stmt = select(TenantPackage).where(
            TenantPackage.id == package_id,
            TenantPackage.del_flag == DelFlag.EXISTS,
        )
        return await self._session.scalar(stmt)

    async def list_all(self) -> list[Tenant]:
        """所有没被删掉的租户，按主键排。

        不分页：这张表的行数是"这个部署有几家企业"，量级和菜单表一样，登录页要的就是全量。
        按主键排是为了每次调用的顺序一致，否则下拉框的排列会随执行计划变。
        """
        stmt = select(Tenant).where(Tenant.del_flag == DelFlag.EXISTS).order_by(Tenant.id)
        return list(await self._session.scalars(stmt))

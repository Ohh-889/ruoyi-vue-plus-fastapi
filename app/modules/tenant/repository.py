"""租户表的持久化。

`sys_tenant` 自己不带隔离列，查询条件只有软删除那一条。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.mixins import DelFlag
from app.modules.tenant.models import Tenant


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

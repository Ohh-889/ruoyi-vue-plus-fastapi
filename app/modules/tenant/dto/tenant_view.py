"""一个租户的对外视图。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.modules.tenant.models import Tenant


@dataclass(frozen=True, slots=True)
class TenantView:
    """租户管理页的列表、详情和导出都用它。"""

    id: int
    tenant_id: str
    contact_user_name: str | None
    contact_phone: str | None
    company_name: str | None
    license_number: str | None
    address: str | None
    intro: str | None
    domain: str | None
    remark: str | None
    package_id: int | None
    expire_time: datetime | None
    account_count: int
    status: str
    created_at: datetime | None

    @classmethod
    def from_row(cls, tenant: Tenant) -> TenantView:
        return cls(
            id=tenant.id,
            tenant_id=tenant.tenant_id,
            contact_user_name=tenant.contact_user_name,
            contact_phone=tenant.contact_phone,
            company_name=tenant.company_name,
            license_number=tenant.license_number,
            address=tenant.address,
            intro=tenant.intro,
            domain=tenant.domain,
            remark=tenant.remark,
            package_id=tenant.package_id,
            expire_time=tenant.expire_time,
            account_count=tenant.account_count,
            status=tenant.status,
            created_at=tenant.created_at,
        )

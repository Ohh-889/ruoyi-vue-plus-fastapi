"""登录页租户下拉框里的一项。"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.tenant.models import Tenant


@dataclass(frozen=True, slots=True)
class TenantOption:
    """选哪家企业，登录时就带哪个 tenant_id。

    只有三个字段，联系人、过期时间这些不给出去——这是个不要凭据就能调的接口，
    多一个字段就是多一条能被匿名抓走的企业信息。
    """

    tenant_id: str
    company_name: str
    domain: str

    @classmethod
    def from_row(cls, tenant: Tenant) -> TenantOption:
        # 企业名和域名都可空，给空串而不是 null：前端拿它直接显示和比较，少一层判空。
        return cls(
            tenant_id=tenant.tenant_id,
            company_name=tenant.company_name or "",
            domain=tenant.domain or "",
        )

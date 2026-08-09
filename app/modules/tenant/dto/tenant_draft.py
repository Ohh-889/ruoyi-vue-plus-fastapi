"""修改租户时能改的那些字段。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.modules.tenant.constants import UNLIMITED_ACCOUNTS
from app.modules.tenant.models import Tenant
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class TenantDraft:
    """新增和修改共用的那份企业资料。

    没有 `tenant_id` 和 `package_id`：编号一辈子不变，套餐改了要走
    `TenantAdminService.sync_package`，那件事得连角色的菜单授权一起重算，不是改一列就完了。
    """

    contact_user_name: str
    contact_phone: str
    company_name: str
    license_number: str | None = None
    address: str | None = None
    intro: str | None = None
    domain: str | None = None
    remark: str | None = None
    expire_time: datetime | None = None
    account_count: int = UNLIMITED_ACCOUNTS
    status: Status = Status.NORMAL

    def apply_to(self, tenant: Tenant) -> Tenant:
        """把入参写到租户行上。新增和修改共用，各写一遍的话两边会各漏各的字段。

        不碰 tenant_id 和 package_id，理由见类上那段。
        """
        tenant.contact_user_name = self.contact_user_name
        tenant.contact_phone = self.contact_phone
        tenant.company_name = self.company_name
        tenant.license_number = self.license_number
        tenant.address = self.address
        tenant.intro = self.intro
        tenant.domain = self.domain
        tenant.remark = self.remark
        tenant.expire_time = self.expire_time
        tenant.account_count = self.account_count
        tenant.status = self.status
        return tenant

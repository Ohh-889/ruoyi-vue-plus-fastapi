"""租户的筛选条件，不含分页。

导出接口直接收它：导出的是筛选条件命中的全部数据，分页参数收下来也不会生效。列表接口收
`TenantListQuery`，那个在这些字段之上加了分页。
"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, SortQuery
from app.core.serialization import to_database_time
from app.modules.tenant.constants import (
    ADDRESS_MAX_LENGTH,
    COMPANY_NAME_MAX_LENGTH,
    CONTACT_PHONE_MAX_LENGTH,
    CONTACT_USER_NAME_MAX_LENGTH,
    DOMAIN_MAX_LENGTH,
    INTRO_MAX_LENGTH,
    LICENSE_NUMBER_MAX_LENGTH,
    TENANT_ID_LENGTH,
)
from app.modules.tenant.listing import TenantCriteria
from app.modules.tenant.repository import TENANT_SORTABLE_FIELDS
from app.shared.enums import Status


class TenantFilterQuery(SortQuery, RuoYiBaseQuery):
    """租户列表支持的筛选项，对应 RuoYi SysTenantBo。

    联系人、企业名称、域名是模糊匹配，其余等值，和 RuoYi `buildQueryWrapper` 一致。

    不收 `expireTime`：RuoYi 那条是等值匹配，而过期时间精确到秒，填了永远查不出东西。
    前端照旧带这个参数不会报错，只是不生效。
    """

    tenant_id: str | None = Field(None, alias="tenantId", max_length=TENANT_ID_LENGTH)
    contact_user_name: str | None = Field(
        None, alias="contactUserName", max_length=CONTACT_USER_NAME_MAX_LENGTH
    )
    contact_phone: str | None = Field(
        None, alias="contactPhone", max_length=CONTACT_PHONE_MAX_LENGTH
    )
    company_name: str | None = Field(None, alias="companyName", max_length=COMPANY_NAME_MAX_LENGTH)
    license_number: str | None = Field(
        None, alias="licenseNumber", max_length=LICENSE_NUMBER_MAX_LENGTH
    )
    address: str | None = Field(None, max_length=ADDRESS_MAX_LENGTH)
    intro: str | None = Field(None, max_length=INTRO_MAX_LENGTH)
    domain: str | None = Field(None, max_length=DOMAIN_MAX_LENGTH)
    package_id: int | None = Field(None, alias="packageId", gt=0)
    account_count: int | None = Field(None, alias="accountCount")
    status: Status | None = None

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> TenantFilterQuery:
        self.check_sort_fields(TENANT_SORTABLE_FIELDS)
        return self

    def to_criteria(self) -> TenantCriteria:
        return TenantCriteria(
            tenant_id=self.tenant_id,
            contact_user_name=self.contact_user_name,
            contact_phone=self.contact_phone,
            company_name=self.company_name,
            license_number=self.license_number,
            address=self.address,
            intro=self.intro,
            domain=self.domain,
            package_id=self.package_id,
            account_count=self.account_count,
            status=self.status,
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )

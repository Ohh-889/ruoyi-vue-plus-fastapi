"""一个租户的对外表示。列表、详情和写入的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.tenant.service import TenantView


class TenantResponse(BaseModel):
    """一个租户，对应 RuoYi SysTenantVo。

    不回开通时那个管理员账号的账号名和密码：`SysTenantVo` 上就没有这两列，它们建完就属于
    user 上下文了。租户表里也从来没存过密码。
    """

    model_config = ConfigDict(populate_by_name=True)

    id: int | str
    tenant_id: str = Field(alias="tenantId")
    contact_user_name: str | None = Field(None, alias="contactUserName")
    contact_phone: str | None = Field(None, alias="contactPhone")
    company_name: str | None = Field(None, alias="companyName")
    license_number: str | None = Field(None, alias="licenseNumber")
    address: str | None = None
    intro: str | None = None
    domain: str | None = None
    remark: str | None = None
    package_id: int | str | None = Field(None, alias="packageId")
    expire_time: str | None = Field(None, alias="expireTime")
    account_count: int = Field(alias="accountCount")
    status: str
    create_time: str | None = Field(None, alias="createTime")

    @classmethod
    def from_view(cls, view: TenantView) -> TenantResponse:
        return cls(
            id=serialize_long(view.id),
            tenant_id=view.tenant_id,
            contact_user_name=view.contact_user_name,
            contact_phone=view.contact_phone,
            company_name=view.company_name,
            license_number=view.license_number,
            address=view.address,
            intro=view.intro,
            domain=view.domain,
            remark=view.remark,
            package_id=serialize_long(view.package_id),
            expire_time=format_datetime(view.expire_time),
            account_count=view.account_count,
            status=view.status,
            create_time=format_datetime(view.created_at),
        )

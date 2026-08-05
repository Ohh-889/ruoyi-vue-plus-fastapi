"""`GET /auth/tenant/list` 的响应体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.tenant.service import TenantChoices, TenantOption


class LoginTenantOption(BaseModel):
    """下拉框里的一项。字段名对齐 RuoYi 的 TenantListVo，前端不用改取值。"""

    model_config = ConfigDict(populate_by_name=True)

    # 字符串不是整数：登录请求里带回来的 tenantId 就是这个值，`sys_user.tenant_id` 存的
    # 也是字符串，默认租户是 "000000"，转成数字会掉前导零。
    tenant_id: str = Field(alias="tenantId", description="租户编号，登录时原样带回来")
    company_name: str = Field(alias="companyName", description="企业名称，下拉框显示的就是它")
    domain: str = Field(description="绑定的域名，没配就是空串")

    @classmethod
    def from_option(cls, option: TenantOption) -> LoginTenantOption:
        return cls(
            tenant_id=option.tenant_id,
            company_name=option.company_name,
            domain=option.domain,
        )


class LoginTenantResponse(BaseModel):
    """登录页要的租户信息，不需要登录就能拿。"""

    model_config = ConfigDict(populate_by_name=True)

    tenant_enabled: bool = Field(
        alias="tenantEnabled", description="这个部署是不是多租户，false 时前端不显示下拉框"
    )
    # 字段名是 voList 而不是 tenants：RuoYi 的 LoginTenantVo 叫这个，照抄前端不用改。
    # Python 这边仍然写有意义的名字，靠 alias 换。
    tenants: list[LoginTenantOption] = Field(
        alias="voList", default_factory=list, description="能选的租户，关闭多租户时是空的"
    )

    @classmethod
    def from_choices(cls, choices: TenantChoices) -> LoginTenantResponse:
        return cls(
            tenant_enabled=choices.enabled,
            tenants=[LoginTenantOption.from_option(option) for option in choices.options],
        )

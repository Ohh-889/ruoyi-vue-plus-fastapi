"""修改租户的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.tenant.api.v1.schemas.tenant_profile_request import TenantProfileRequest


class TenantUpdateRequest(TenantProfileRequest):
    """`PUT /system/tenant` 的请求体，对应 RuoYi SysTenantBo 的 EditGroup。

    不收 `tenantId` 和 `packageId`。RuoYi 收下这两个字段但在 service 里置空再更新，等于收了
    不用；这里干脆不收，Swagger 上就看不到两个填了不生效的参数。换套餐要走
    `GET /system/tenant/syncTenantPackage`，那件事得连角色的菜单授权一起重算。
    """

    id: int = Field(gt=0, description="主键")

"""修改租户套餐的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.tenant.api.v1.schemas.tenant_package_save_request import TenantPackageSaveRequest


class TenantPackageUpdateRequest(TenantPackageSaveRequest):
    """`PUT /system/tenant/package` 的请求体，对应 RuoYi SysTenantPackageBo 的 EditGroup。

    比新增只多一个主键，其余字段一字不差，所以直接继承。租户那两个请求体没这么写，是因为那边
    新增多了账号密码套餐三项、修改多了 id，谁继承谁都会拖进不该有的字段。
    """

    package_id: int = Field(alias="packageId", gt=0, description="租户套餐id")

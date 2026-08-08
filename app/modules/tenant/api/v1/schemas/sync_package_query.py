"""同步租户套餐的查询参数。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.tenant.constants import TENANT_ID_LENGTH


class SyncPackageQuery(BaseModel):
    """`GET /system/tenant/syncTenantPackage` 的入参。

    两个参数都在 query 上，不在 body 里：RuoYi 那条接口是 GET，前端已经这么调了，改成
    POST 要两个仓库一起发版。
    """

    model_config = ConfigDict(populate_by_name=True)

    tenant_id: str = Field(
        alias="tenantId",
        min_length=1,
        max_length=TENANT_ID_LENGTH,
        description="租户编号",
    )
    package_id: int = Field(alias="packageId", gt=0, description="套餐编号")

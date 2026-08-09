"""修改租户套餐状态的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.shared.enums import Status


class TenantPackageStatusRequest(BaseModel):
    """`PUT /system/tenant/package/changeStatus` 的请求体。

    只收主键和状态。RuoYi 那条走的是整个 BO 再 `updateById`，靠 MyBatis-Plus 忽略 null 才只
    改了状态一列——前端顺手多带一个 `packageName` 上来就会连名字一起改掉，而接口名说的是改
    状态。
    """

    model_config = ConfigDict(populate_by_name=True)

    package_id: int = Field(alias="packageId", gt=0, description="租户套餐id")
    status: Status = Field(description="状态（0正常 1停用）")

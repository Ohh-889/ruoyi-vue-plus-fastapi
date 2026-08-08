"""修改租户状态的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.shared.enums import Status


class TenantStatusRequest(BaseModel):
    """`PUT /system/tenant/changeStatus` 的请求体。

    定位用主键，和 RuoYi 的 `updateTenantStatus` 一致（它拿 `bo.getId()` 更新）。请求里那个
    `tenantId` 不收：RuoYi 用它做"不许操作管理租户"的判断，而那是客户端传来的值，不传就绕过
    了整道检查。这里按主键从库里读出来再判。
    """

    model_config = ConfigDict(populate_by_name=True)

    id: int = Field(gt=0, description="主键")
    status: Status = Field(description="租户状态（0正常 1停用）")

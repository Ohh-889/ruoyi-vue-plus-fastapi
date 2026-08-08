"""新增租户的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.tenant.api.v1.schemas.tenant_profile_request import TenantProfileRequest
from app.modules.tenant.constants import (
    ADMIN_PASSWORD_MAX_LENGTH,
    ADMIN_PASSWORD_MIN_LENGTH,
    ADMIN_USERNAME_MAX_LENGTH,
    ADMIN_USERNAME_MIN_LENGTH,
)
from app.modules.tenant.service import TenantCreation


class TenantSaveRequest(TenantProfileRequest):
    """`POST /system/tenant` 的请求体，对应 RuoYi SysTenantBo 的 AddGroup。

    不收 `tenantId`：那一串由服务端随机生成。让调用方指定的话，谁都能挑一个已经删掉的租户
    的编号建新租户，然后一进去就看到上一家的全部数据。

    账号和密码是开通时那个管理员账号的，建完就落进 `sys_user`，租户表不存它们。整个请求体走
    `@api_encrypt`，密码不会以明文出现在网络上，也不会进操作日志。
    """

    username: str = Field(
        min_length=ADMIN_USERNAME_MIN_LENGTH,
        max_length=ADMIN_USERNAME_MAX_LENGTH,
        description="管理员账号",
    )
    password: str = Field(
        min_length=ADMIN_PASSWORD_MIN_LENGTH,
        max_length=ADMIN_PASSWORD_MAX_LENGTH,
        description="管理员密码",
    )
    package_id: int = Field(alias="packageId", gt=0, description="租户套餐编号")

    def to_creation(self) -> TenantCreation:
        return TenantCreation(
            draft=self.to_draft(),
            package_id=self.package_id,
            username=self.username,
            password=self.password,
        )

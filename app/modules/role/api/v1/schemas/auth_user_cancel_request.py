"""取消单个用户授权的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AuthUserCancelRequest(BaseModel):
    """`PUT /system/role/authUser/cancel` 的请求体，对应 RuoYi 的 SysUserRole。"""

    model_config = ConfigDict(populate_by_name=True)

    user_id: int = Field(alias="userId", gt=0, description="用户ID")
    role_id: int = Field(alias="roleId", gt=0, description="角色ID")

"""修改用户状态的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.shared.enums import Status


class UserStatusRequest(BaseModel):
    """`PUT /system/user/changeStatus` 的请求体。

    RuoYi 收的是整个 SysUserBo 但只用这两个字段。
    """

    model_config = ConfigDict(populate_by_name=True)

    user_id: int = Field(alias="userId", gt=0, description="用户ID")
    status: Status = Field(description="账号状态（0正常 1停用）")

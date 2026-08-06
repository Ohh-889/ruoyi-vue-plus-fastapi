"""重置密码的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.user.constants import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH


class UserPasswordRequest(BaseModel):
    """`PUT /system/user/resetPwd` 的请求体。

    和 `changeStatus` 一样，RuoYi 收的是整个 SysUserBo 但只用这两个字段。

    不校验旧密码：这是管理员替别人重置，他本来就没有对方的旧密码。用户自己改密码是另一条
    接口，那条要验。
    """

    model_config = ConfigDict(populate_by_name=True)

    user_id: int = Field(alias="userId", gt=0, description="用户ID")
    password: str = Field(
        min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH, description="新密码"
    )

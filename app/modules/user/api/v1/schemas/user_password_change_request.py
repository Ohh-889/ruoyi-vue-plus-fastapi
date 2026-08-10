"""个人中心改密码的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.user.constants import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH


class UserPasswordChangeRequest(BaseModel):
    """`PUT /system/user/profile/updatePwd` 的请求体，对应 RuoYi SysUserPasswordBo。

    和管理端那条 `resetPwd`（`user_password_request.py`）的区别是它要旧密码：那条是管理员替
    别人重置，他本来就没有对方的旧密码。
    """

    model_config = ConfigDict(populate_by_name=True)

    old_password: str = Field(
        alias="oldPassword",
        min_length=1,
        max_length=PASSWORD_MAX_LENGTH,
        description="旧密码",
    )
    # 旧密码只卡"不为空"，不卡 PASSWORD_MIN_LENGTH：从 RuoYi 导过来的账号可能是在更松的
    # 规则下设的密码，按新下限卡会让这些人连改密码这条路都走不了。新密码照新规则收。
    new_password: str = Field(
        alias="newPassword",
        min_length=PASSWORD_MIN_LENGTH,
        max_length=PASSWORD_MAX_LENGTH,
        description="新密码",
    )

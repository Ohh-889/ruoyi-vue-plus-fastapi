"""修改用户的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.user.api.v1.schemas.user_save_request import UserSaveRequest


class UserUpdateRequest(UserSaveRequest):
    """新增那份加一个 id。继承是为了让两个请求体的字段一起变，分开写会漏。

    `password` 跟着继承下来只是为了收下 RuoYi 前端原样回传的整个 SysUserBo，改号这条路不读
    它——把它接上等于给"编辑用户"这个权限附赠了改任何人密码的能力，而重置密码是单独一条
    接口、单独一个权限点。
    """

    user_id: int = Field(alias="userId", gt=0, description="用户ID")

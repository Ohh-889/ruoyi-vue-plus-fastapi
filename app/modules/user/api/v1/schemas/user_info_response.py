"""当前登录者的信息：本人 + 他手里的权限标识和角色标识。"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from app.modules.user.api.binding import UserBinding
from app.modules.user.api.v1.schemas.user_response import UserResponse
from app.modules.user.listing import UserListItem


class UserInfoResponse(BaseModel):
    """对应 RuoYi UserInfoVo。前端登录后打这条接口，路由守卫和按钮显隐都靠它。

    `permissions` 和 `roles` 是两套东西：前者是菜单上挂的权限标识（`system:user:edit`），
    后者是角色标识（`admin`）。超管的 permissions 是一个通配符 `*:*:*`。

    顶层的 `roles` 是标识，`user.roles` 是完整的角色对象。要显示角色名读后者，别拿标识当
    名字用——标识是给判断权限的，改名不会跟着改。
    """

    model_config = ConfigDict(populate_by_name=True)

    user: UserResponse
    permissions: list[str]
    roles: list[str]

    @classmethod
    def of(
        cls,
        item: UserListItem,
        binding: UserBinding,
        *,
        permissions: Sequence[str],
        roles: Sequence[str],
    ) -> UserInfoResponse:
        return cls(
            user=UserResponse.from_item(item, binding),
            permissions=list(permissions),
            roles=list(roles),
        )

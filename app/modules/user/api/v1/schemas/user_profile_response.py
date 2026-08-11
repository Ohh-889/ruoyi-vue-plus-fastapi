"""个人中心的响应：本人那一行，加上角色名和岗位名拼成的两个串。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.user.api.binding import UserBinding
from app.modules.user.api.v1.schemas.user_response import UserResponse
from app.modules.user.listing import UserListItem


class UserProfileResponse(BaseModel):
    """对应 RuoYi SysProfileController 里那个 ProfileVo record。

    `user` 用的是列表和详情里同一份 `UserResponse`，没有照抄 RuoYi 的 ProfileUserVo。那份是
    为了让人在个人中心看得见自己的手机号才单开的，本项目改成在路由上挂 `allow_self_view()`
    整体放行，同一个用户对象因此只有一份契约。

    `roleGroup` / `postGroup` 是角色名、岗位名用逗号拼起来的串，个人中心页面直接显示它。要按
    角色做判断读 `user.roles`，别去 split 这两个串——角色名里出现逗号就会拆错。
    """

    model_config = ConfigDict(populate_by_name=True)

    user: UserResponse
    role_group: str = Field(alias="roleGroup")
    post_group: str = Field(alias="postGroup")

    @classmethod
    def of(cls, item: UserListItem, binding: UserBinding) -> UserProfileResponse:
        return cls(
            user=UserResponse.from_item(item, binding),
            role_group=",".join(role.role_name for role in binding.roles),
            post_group=",".join(post.post_name for post in binding.posts),
        )

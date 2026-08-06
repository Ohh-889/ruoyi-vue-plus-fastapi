"""用户详情：本人、他挂着的角色和岗位，加上表单要的候选项。"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import serialize_long
from app.modules.post.service import PostView
from app.modules.role.service import AssignableRole
from app.modules.user.api.binding import UserBinding
from app.modules.user.api.v1.schemas.post_response import PostResponse
from app.modules.user.api.v1.schemas.role_response import RoleResponse
from app.modules.user.api.v1.schemas.user_response import UserResponse
from app.modules.user.listing import UserListItem
from app.modules.user.service import UserDetail


class UserDetailResponse(BaseModel):
    """对应 RuoYi SysUserInfoVo。

    新增用户的表单也打这条接口（不带 userId），那时只有 `roles` 和 `posts` 两份候选，其余
    一律是 null——前端据此判断这是"新增"还是"编辑"。

    有 userId 时 `postIds` / `posts` 给的是空数组而不是 null，哪怕这个人没挂部门。RuoYi 在
    没有部门时整个字段留 null，前端要为此多写一层判空；空数组表达的是同一件事，而且
    `roleIds` 那边本来就是数组。
    """

    model_config = ConfigDict(populate_by_name=True)

    user: UserResponse | None = None
    role_ids: list[int | str] | None = Field(None, alias="roleIds")
    roles: list[RoleResponse]
    post_ids: list[int | str] | None = Field(None, alias="postIds")
    posts: list[PostResponse] | None = None

    @classmethod
    def of(
        cls,
        *,
        detail: UserDetail | None,
        binding: UserBinding | None,
        roles: Sequence[AssignableRole],
        posts: Sequence[PostView],
    ) -> UserDetailResponse:
        role_options = [RoleResponse.from_assignable(role) for role in roles]
        if detail is None or binding is None:
            return cls(roles=role_options)

        return cls(
            user=UserResponse.from_item(detail.user, binding),
            role_ids=[serialize_long(role_id) for role_id in detail.role_ids],
            roles=role_options,
            post_ids=[serialize_long(post_id) for post_id in detail.post_ids],
            posts=[PostResponse.from_view(post) for post in posts],
        )

    @classmethod
    def of_authorization(
        cls, item: UserListItem, binding: UserBinding, roles: Sequence[AssignableRole]
    ) -> UserDetailResponse:
        """授权界面要的两样：这个人，以及全部角色（他挂着的那几个 `flag` 为 true）。

        岗位的两个顶层字段留 null，和 RuoYi 的 `authRole` 一致：那个界面只管角色。`user`
        里的岗位照常给，那是"这个人是什么样"的一部分，和界面无关。
        """
        return cls(
            user=UserResponse.from_item(item, binding),
            role_ids=[serialize_long(role_id) for role_id in binding.role_ids],
            roles=[RoleResponse.from_assignable(role) for role in roles],
        )

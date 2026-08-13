"""一个用户的对外表示。列表、下拉框、部门成员和详情里的 `user` 都是它。"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.sensitive import Sensitive, Strategy
from app.core.serialization import format_datetime, serialize_long
from app.core.translation import Translated, TransType
from app.modules.user.api.binding import UserBinding
from app.modules.user.api.v1.schemas.post_response import PostResponse
from app.modules.user.api.v1.schemas.role_response import RoleResponse
from app.modules.user.constants import UserPerm
from app.modules.user.listing import UserListItem


class UserResponse(BaseModel):
    """一个用户，对应 RuoYi SysUserVo。

    密码不在这里，RuoYi 那边靠 `@JsonIgnore` 挡着；这份契约里根本没有这个字段，也就没有
    "哪天注解掉了"这种可能。

    末尾那四个字段是这个人身上挂着的角色和岗位，每条回用户的接口都填，前端拿到一个 user 就
    能显示角色名，不用再打一次详情。id 和对象两份都给：表格显示读对象，表单回填读 id。

    RuoYi SysUserVo 里那个单角色的 `roleId` 这份契约没有——它在 RuoYi 那边也没有任何查询会
    填，位置换成了 `posts`，和 `roles` 对称。
    """

    model_config = ConfigDict(populate_by_name=True)

    user_id: int | str = Field(alias="userId")
    tenant_id: str = Field(alias="tenantId")
    dept_id: int | str | None = Field(None, alias="deptId")
    username: str = Field(alias="userName")
    nickname: str = Field(alias="nickName")
    user_type: str = Field(alias="userType")
    # 这两个按权限脱敏，没有 system:user:edit 的人拿到的是掩码。个人中心回的是本人这一行，
    # 那条路由挂 `allow_self_view()` 整体放行，不是靠另建一份不带注解的响应体。
    email: Annotated[str, Sensitive(Strategy.EMAIL, perms=[UserPerm.EDIT])]
    phonenumber: Annotated[str, Sensitive(Strategy.PHONE, perms=[UserPerm.EDIT])]
    sex: str
    # 库里存的是文件 id，回出去的是访问地址（RuoYi 用 `@Translation(OSS_ID_TO_URL)` 做同一件
    # 事）。对照表由 `UserBindingLoader` 一页一次备好，没备过序列化就抛。
    avatar: Annotated[int | None, Translated(TransType.OSS_ID_TO_URL)] = None
    status: str
    login_ip: str | None = Field(None, alias="loginIp")
    login_date: str | None = Field(None, alias="loginDate")
    remark: str | None = None
    create_time: str = Field(alias="createTime")
    dept_name: str = Field(alias="deptName")
    post_ids: list[int | str] = Field(alias="postIds")
    role_ids: list[int | str] = Field(alias="roleIds")
    roles: list[RoleResponse]
    posts: list[PostResponse]

    @classmethod
    def from_item(cls, item: UserListItem, binding: UserBinding) -> UserResponse:
        """`binding` 由 `UserBindingLoader` 装好，一批人一次查完再逐个转。

        没挂任何角色或岗位的人给空数组，不是 null：这四个字段每条接口都填，"没查"这种状态
        不存在。
        """
        return cls(
            user_id=serialize_long(item.id),
            tenant_id=item.tenant_id,
            dept_id=serialize_long(item.dept_id),
            username=item.username,
            nickname=item.nickname,
            user_type=item.user_type,
            email=item.email or "",
            phonenumber=item.phone or "",
            sex=item.sex,
            avatar=item.avatar,
            status=item.status,
            login_ip=item.login_ip,
            login_date=format_datetime(item.login_date),
            remark=item.remark,
            create_time=format_datetime(item.created_at),
            dept_name=item.dept_name,
            post_ids=[serialize_long(post_id) for post_id in binding.post_ids],
            role_ids=[serialize_long(role_id) for role_id in binding.role_ids],
            roles=[RoleResponse.from_view(role) for role in binding.roles],
            posts=[PostResponse.from_view(post) for post in binding.posts],
        )

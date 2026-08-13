"""已分配 / 未分配用户列表的一行。

和 user 模块自己那个列表响应长得一样，重新声明一遍的理由见 `auth_user_query.py`。
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.sensitive import Sensitive, Strategy
from app.core.serialization import format_datetime, serialize_long
from app.core.translation import Translated, TransType
from app.modules.user.constants import UserPerm
from app.modules.user.listing import UserListItem


class AuthUserResponse(BaseModel):
    """一个用户，对应 RuoYi SysUserVo。

    后面那四个字段（角色、岗位）这两条接口不填。RuoYi 的 SQL 只 select 了用户表的几列，反序
    列化出来同样是 null，前端的穿梭框也只读账号、昵称、手机号和状态。
    """

    model_config = ConfigDict(populate_by_name=True)

    user_id: int | str = Field(alias="userId")
    tenant_id: str = Field(alias="tenantId")
    dept_id: int | str | None = Field(None, alias="deptId")
    username: str = Field(alias="userName")
    nickname: str = Field(alias="nickName")
    user_type: str = Field(alias="userType")
    # 和 user 模块那份列表同一套脱敏声明。这两条接口回的是同一批人的同一批字段，只在那边
    # 脱敏等于留了个从角色授权页绕过去看明文的口子。
    email: Annotated[str, Sensitive(Strategy.EMAIL, perms=[UserPerm.EDIT])]
    phonenumber: Annotated[str, Sensitive(Strategy.PHONE, perms=[UserPerm.EDIT])]
    sex: str
    # 和 user 模块那份列表同一套翻译声明，对照表由本模块那两条路由自己备（那边走的是
    # `UserService.list_users`，不过 user 模块的加载器）。
    avatar: Annotated[int | None, Translated(TransType.OSS_ID_TO_URL)] = None
    status: str
    login_ip: str | None = Field(None, alias="loginIp")
    login_date: str | None = Field(None, alias="loginDate")
    remark: str | None = None
    create_time: str = Field(alias="createTime")
    dept_name: str = Field(alias="deptName")
    post_ids: list[int | str] | None = Field(None, alias="postIds")
    role_id: int | str | None = Field(None, alias="roleId")
    role_ids: list[int | str] | None = Field(None, alias="roleIds")
    roles: list[dict[str, int | str | bool | None]] | None = None

    @classmethod
    def from_item(cls, item: UserListItem) -> AuthUserResponse:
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
            post_ids=None,
            role_id=None,
            role_ids=None,
            roles=None,
        )

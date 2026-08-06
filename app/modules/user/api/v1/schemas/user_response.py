"""一个用户的对外表示。列表、下拉框、部门成员和详情里的 `user` 都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.user.listing import UserListItem


class UserResponse(BaseModel):
    """一个用户，对应 RuoYi SysUserVo。

    密码不在这里，RuoYi 那边靠 `@JsonIgnore` 挡着；这份契约里根本没有这个字段，也就没有
    "哪天注解掉了"这种可能。

    后面那四个字段（角色、岗位）只有详情接口填得出来，列表类接口一律是 null。RuoYi 的列表
    SQL 同样不 select 它们，前端的表格也不读。
    """

    model_config = ConfigDict(populate_by_name=True)

    user_id: int | str = Field(alias="userId")
    tenant_id: str = Field(alias="tenantId")
    dept_id: int | str | None = Field(None, alias="deptId")
    username: str = Field(alias="userName")
    nickname: str = Field(alias="nickName")
    user_type: str = Field(alias="userType")
    email: str
    phonenumber: str
    sex: str
    avatar: int | str | None = None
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
    def from_item(cls, item: UserListItem) -> UserResponse:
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
            avatar=serialize_long(item.avatar),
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

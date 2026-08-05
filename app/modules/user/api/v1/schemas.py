"""用户管理 v1 的查询参数和响应。"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.pagination import RuoYiBaseQuery, RuoYiPageQuery
from app.core.serialization import format_datetime, serialize_long
from app.modules.user.constants import USERNAME_MAX_LENGTH
from app.modules.user.listing import UserListFilter, UserListItem
from app.shared.enums import Status

_MAX_FILTER_IDS = 100
_SORT_FIELDS = {
    "userId",
    "deptId",
    "userName",
    "nickName",
    "email",
    "phonenumber",
    "sex",
    "status",
    "loginDate",
    "createTime",
}


class UserListQuery(RuoYiPageQuery, RuoYiBaseQuery):
    """`GET /system/user/list` 的筛选条件，对应 SysUserBo + PageQuery。"""

    model_config = ConfigDict(populate_by_name=True)

    user_id: int | None = Field(None, alias="userId", gt=0)
    dept_id: int | None = Field(None, alias="deptId", gt=0)
    username: str | None = Field(None, alias="userName", max_length=USERNAME_MAX_LENGTH)
    nickname: str | None = Field(None, alias="nickName", max_length=64)
    phone: str | None = Field(None, alias="phonenumber", max_length=11)
    status: Status | None = None
    user_ids: str | None = Field(None, alias="userIds", max_length=2100)
    exclude_user_ids: str | None = Field(None, alias="excludeUserIds", max_length=2100)

    @field_validator("user_ids", "exclude_user_ids")
    @classmethod
    def _validate_id_list(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parts = [part.strip() for part in value.split(",")]
        if len(parts) > _MAX_FILTER_IDS:
            raise ValueError(f"一次最多传 {_MAX_FILTER_IDS} 个用户 ID")
        if any(not part.isdecimal() or int(part) <= 0 for part in parts):
            raise ValueError("用户 ID 列表必须是逗号分隔的正整数")
        return ",".join(parts)

    @model_validator(mode="after")
    def _validate_time_range(self) -> UserListQuery:
        if (
            self.range_begin is not None
            and self.range_end is not None
            and self.range_begin > self.range_end
        ):
            raise ValueError("开始时间不能晚于结束时间")
        unsupported = [item.field for item in self.to_sort() if item.field not in _SORT_FIELDS]
        if unsupported:
            raise ValueError(f"不支持按 {','.join(unsupported)} 排序")
        return self

    def to_filter(self) -> UserListFilter:
        return UserListFilter(
            page=self.to_window(),
            user_id=self.user_id,
            dept_id=self.dept_id,
            username=self.username,
            nickname=self.nickname,
            phone=self.phone,
            status=self.status,
            created_from=_database_time(self.range_begin),
            created_to=_database_time(self.range_end),
            user_ids=_parse_ids(self.user_ids),
            exclude_user_ids=_parse_ids(self.exclude_user_ids),
            sort=self.to_sort(),
        )


class UserListResponse(BaseModel):
    """用户列表的一行，对齐 RuoYi `SysUserVo` 中列表会返回的字段。"""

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
    def from_item(cls, item: UserListItem) -> UserListResponse:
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


def _parse_ids(value: str | None) -> tuple[int, ...]:
    if value is None:
        return ()
    return tuple(int(part) for part in value.split(","))


def _database_time(value: datetime | None) -> datetime | None:
    """审计列存 UTC 的 MySQL DATETIME，查询值也归一成 UTC 无时区时间。"""
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)

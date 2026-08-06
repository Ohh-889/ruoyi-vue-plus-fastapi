"""用户列表的查询条件。"""

from __future__ import annotations

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.core.pagination import RuoYiBaseQuery, RuoYiPageQuery
from app.core.serialization import to_database_time
from app.modules.user.constants import MAX_BINDING_IDS, USERNAME_MAX_LENGTH
from app.modules.user.listing import UserListFilter
from app.shared.enums import Status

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
        if len(parts) > MAX_BINDING_IDS:
            raise ValueError(f"一次最多传 {MAX_BINDING_IDS} 个用户 ID")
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
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            user_ids=_parse_ids(self.user_ids),
            exclude_user_ids=_parse_ids(self.exclude_user_ids),
            sort=self.to_sort(),
        )


def _parse_ids(value: str | None) -> tuple[int, ...]:
    if value is None:
        return ()
    return tuple(int(part) for part in value.split(","))

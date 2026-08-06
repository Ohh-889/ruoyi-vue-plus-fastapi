"""已分配 / 未分配用户列表的查询条件。

字段和 user 模块自己那个用户列表接口重叠，仍然在这里重新声明一遍：那份是 user 模块对它调用方
的契约，跟着它变等于把两个模块的发版绑死。用例的入参 `UserListFilter` 是 user 模块的公开入口，
直接用。
"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiPageQuery
from app.modules.user.listing import UserListFilter
from app.shared.enums import Status

_USERNAME_MAX_LENGTH = 30
_PHONE_MAX_LENGTH = 11

# 这两个列表页只按用户主键排，前端也没给排序入口。留着 orderByColumn 是因为 RuoYi 的 PageQuery
# 到处都收它，传别的字段直接 422。
_SORT_FIELDS = {"userId", "userName", "phonenumber", "status", "createTime"}


class AuthUserQuery(RuoYiPageQuery):
    """`GET /system/role/authUser/{allocated,unallocated}List` 的筛选条件。

    对应 RuoYi SysUserBo 里这两条 SQL 真正用到的那几个字段 + PageQuery。
    """

    role_id: int = Field(alias="roleId", gt=0, description="角色ID")
    username: str | None = Field(None, alias="userName", max_length=_USERNAME_MAX_LENGTH)
    phone: str | None = Field(None, alias="phonenumber", max_length=_PHONE_MAX_LENGTH)
    status: Status | None = None

    @model_validator(mode="after")
    def _validate_sort(self) -> AuthUserQuery:
        unsupported = [item.field for item in self.to_sort() if item.field not in _SORT_FIELDS]
        if unsupported:
            raise ValueError(f"不支持按 {','.join(unsupported)} 排序")
        return self

    def to_allocated_filter(self) -> UserListFilter:
        """挂着这个角色的人。"""
        return self._filter(in_role=self.role_id, not_in_role=None)

    def to_unallocated_filter(self) -> UserListFilter:
        """没挂这个角色的人。"""
        return self._filter(in_role=None, not_in_role=self.role_id)

    def _filter(self, *, in_role: int | None, not_in_role: int | None) -> UserListFilter:
        return UserListFilter(
            page=self.to_window(),
            username=self.username,
            phone=self.phone,
            status=self.status,
            in_role=in_role,
            not_in_role=not_in_role,
            sort=self.to_sort(),
        )

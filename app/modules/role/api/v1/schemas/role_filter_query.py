"""角色的筛选条件，不含分页。

导出接口直接收它：导出的是筛选条件命中的全部数据，分页参数收下来也不会生效。列表接口收
`RoleListQuery`，那个在这些字段之上加了分页。
"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, SortQuery
from app.core.serialization import to_database_time
from app.modules.role.constants import ROLE_KEY_MAX_LENGTH, ROLE_NAME_MAX_LENGTH
from app.modules.role.listing import RoleCriteria
from app.shared.enums import Status

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {
    "roleId",
    "roleName",
    "roleKey",
    "roleSort",
    "dataScope",
    "status",
    "createTime",
}


class RoleFilterQuery(SortQuery, RuoYiBaseQuery):
    """角色列表支持的筛选项，对应 RuoYi SysRoleBo。

    SysRoleBo 上 `roleName` / `roleKey` / `roleSort` 标着不能为空，那是写入时的校验；查询时
    它们都是可选的筛选项。
    """

    role_id: int | None = Field(None, alias="roleId", gt=0)
    role_name: str | None = Field(None, alias="roleName", max_length=ROLE_NAME_MAX_LENGTH)
    role_key: str | None = Field(None, alias="roleKey", max_length=ROLE_KEY_MAX_LENGTH)
    status: Status | None = None

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> RoleFilterQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> RoleCriteria:
        return RoleCriteria(
            role_id=self.role_id,
            role_name=self.role_name,
            role_key=self.role_key,
            status=self.status,
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )

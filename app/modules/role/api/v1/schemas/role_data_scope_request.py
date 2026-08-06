"""分配数据权限的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.role.constants import MAX_BINDING_IDS, DataScope
from app.modules.role.service import DataScopeDraft


class RoleDataScopeRequest(BaseModel):
    """`PUT /system/role/dataScope` 的请求体。

    RuoYi 收的是整个 SysRoleBo，但那条路只改这几列（其余字段 MyBatis-Plus 按 null 跳过），
    所以这里只声明真正会生效的部分。多传的字段照常被忽略。
    """

    model_config = ConfigDict(populate_by_name=True)

    role_id: int = Field(alias="roleId", gt=0, description="角色ID")
    data_scope: DataScope = Field(alias="dataScope", description="数据范围")
    dept_check_strictly: bool = Field(
        True, alias="deptCheckStrictly", description="部门树选择项是否关联显示"
    )
    dept_ids: list[int] = Field(
        default_factory=list,
        alias="deptIds",
        max_length=MAX_BINDING_IDS,
        description="自定义数据权限勾中的部门ID",
    )

    def to_draft(self) -> DataScopeDraft:
        return DataScopeDraft(
            data_scope=self.data_scope,
            dept_check_strictly=self.dept_check_strictly,
            dept_ids=tuple(self.dept_ids),
        )

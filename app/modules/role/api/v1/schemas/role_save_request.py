"""新增角色的请求体。修改角色在它基础上加一个 id，见 `role_update_request.py`。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.role.constants import (
    MAX_BINDING_IDS,
    REMARK_MAX_LENGTH,
    ROLE_KEY_MAX_LENGTH,
    ROLE_NAME_MAX_LENGTH,
    DataScope,
)
from app.modules.role.service import RoleDraft
from app.shared.enums import Status


class RoleSaveRequest(BaseModel):
    """新增角色的请求体，对应 RuoYi SysRoleBo。

    `deptIds` 不在这里：它只被"分配数据权限"那条路用，跟着新增一起收会让人以为在这里配了
    也算数。
    """

    model_config = ConfigDict(populate_by_name=True)

    role_name: str = Field(
        alias="roleName", min_length=1, max_length=ROLE_NAME_MAX_LENGTH, description="角色名称"
    )
    role_key: str = Field(
        alias="roleKey", min_length=1, max_length=ROLE_KEY_MAX_LENGTH, description="角色权限字符串"
    )
    role_sort: int = Field(alias="roleSort", ge=0, description="显示顺序")
    data_scope: DataScope = Field(DataScope.ALL, alias="dataScope", description="数据范围")
    menu_check_strictly: bool = Field(
        True, alias="menuCheckStrictly", description="菜单树选择项是否关联显示"
    )
    dept_check_strictly: bool = Field(
        True, alias="deptCheckStrictly", description="部门树选择项是否关联显示"
    )
    status: Status = Status.NORMAL
    remark: str | None = Field(None, max_length=REMARK_MAX_LENGTH)
    menu_ids: list[int] = Field(
        default_factory=list,
        alias="menuIds",
        max_length=MAX_BINDING_IDS,
        description="授予的菜单ID，提交的是整棵树的勾选状态",
    )

    def to_draft(self) -> RoleDraft:
        return RoleDraft(
            role_name=self.role_name,
            role_key=self.role_key,
            role_sort=self.role_sort,
            data_scope=self.data_scope,
            menu_check_strictly=self.menu_check_strictly,
            dept_check_strictly=self.dept_check_strictly,
            status=self.status,
            remark=self.remark,
            menu_ids=tuple(self.menu_ids),
        )

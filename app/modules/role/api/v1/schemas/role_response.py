"""一个角色的对外表示。列表、详情、下拉框和写入的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.role.service import RoleView


class RoleResponse(BaseModel):
    """一个角色，对应 RuoYi SysRoleVo。

    `flag` 和 `superAdmin` 是 SysRoleVo 上两个 getter 序列化出来的字段，前端的角色下拉框读
    它们。`flag`（用户是否拥有此角色）在本控制器的几条接口里恒为 false，RuoYi 只在"按用户查
    角色"那条路上才置真。
    """

    model_config = ConfigDict(populate_by_name=True)

    role_id: int | str = Field(alias="roleId")
    role_name: str = Field(alias="roleName")
    role_key: str = Field(alias="roleKey")
    role_sort: int = Field(alias="roleSort")
    data_scope: str = Field(alias="dataScope")
    menu_check_strictly: bool = Field(alias="menuCheckStrictly")
    dept_check_strictly: bool = Field(alias="deptCheckStrictly")
    status: str
    remark: str | None = None
    create_time: str | None = Field(None, alias="createTime")
    flag: bool = False
    super_admin: bool = Field(alias="superAdmin")

    @classmethod
    def from_view(cls, view: RoleView) -> RoleResponse:
        return cls(
            role_id=serialize_long(view.id),
            role_name=view.role_name,
            role_key=view.role_key,
            role_sort=view.role_sort,
            data_scope=view.data_scope,
            menu_check_strictly=view.menu_check_strictly,
            dept_check_strictly=view.dept_check_strictly,
            status=view.status,
            remark=view.remark,
            create_time=format_datetime(view.created_at),
            flag=False,
            super_admin=view.is_super_admin,
        )

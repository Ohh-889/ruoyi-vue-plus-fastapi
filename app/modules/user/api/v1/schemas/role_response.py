"""用户表单里那份角色候选。

和角色模块自己那份长得一样，重新声明一遍是因为那份是角色模块对它调用方的契约，跟着它变等于
把两个模块的发版绑死。用例的出参 `AssignableRole` 是角色模块的公开入口，直接用。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.role.service import AssignableRole, RoleView


class RoleResponse(BaseModel):
    """一个角色，对应 RuoYi SysRoleVo。

    `flag` 是"这个人挂着这个角色没有"，授权界面的复选框读它。RuoYi 只在按用户查角色的那条路
    上才置真，别处恒为 false。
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
    def from_assignable(cls, assignable: AssignableRole) -> RoleResponse:
        return cls.from_view(assignable.role, flag=assignable.assigned)

    @classmethod
    def from_view(cls, view: RoleView, *, flag: bool = True) -> RoleResponse:
        """`user.roles` 里的每一条都是他挂着的，所以 `flag` 默认真。

        候选列表那条路走 `from_assignable`，那里 `flag` 才有"勾没勾上"的意思。
        """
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
            flag=flag,
            super_admin=view.is_super_admin,
        )

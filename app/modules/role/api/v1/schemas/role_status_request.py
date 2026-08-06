"""修改角色状态的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.shared.enums import Status


class RoleStatusRequest(BaseModel):
    """`PUT /system/role/changeStatus` 的请求体。

    和 `dataScope` 一样，RuoYi 收的是整个 SysRoleBo 但只用这两个字段。
    """

    model_config = ConfigDict(populate_by_name=True)

    role_id: int = Field(alias="roleId", gt=0, description="角色ID")
    status: Status = Field(description="角色状态（0正常 1停用）")

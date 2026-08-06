"""修改角色的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.role.api.v1.schemas.role_save_request import RoleSaveRequest


class RoleUpdateRequest(RoleSaveRequest):
    """新增那份加一个 id。继承是为了让两个请求体的字段一起变，分开写会漏。"""

    role_id: int = Field(alias="roleId", gt=0, description="角色ID")

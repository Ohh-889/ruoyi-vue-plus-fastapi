"""修改部门的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.dept.api.v1.schemas.dept_save_request import DeptSaveRequest


class DeptUpdateRequest(DeptSaveRequest):
    """比新增多一个部门 id，放在 body 里而不是路径上，和 RuoYi 一致。"""

    dept_id: int = Field(alias="deptId", gt=0)

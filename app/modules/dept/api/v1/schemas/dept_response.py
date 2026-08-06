"""一个部门的对外表示。列表、详情、下拉框、新增和修改的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.dept.service import DeptView


class DeptResponse(BaseModel):
    """一个部门，对应 RuoYi SysDeptVo。

    `parentName` 只有详情接口有值，列表里是 null，和 RuoYi 一样：前端手里已经有整棵树，自己
    对得出父节点名，为每一行多查一次是 N+1。

    `children` 恒为空数组：列表和详情返回的都是平铺结构，树由前端按 `parentId` 自己组
    （RuoYi-Vue 的 `handleTree`）。发一个永远空的字段是为了和 SysDeptVo 逐字段对齐，前端照搬
    过来不用改。
    """

    model_config = ConfigDict(populate_by_name=True)

    dept_id: int | str = Field(alias="deptId")
    parent_id: int | str = Field(alias="parentId")
    parent_name: str | None = Field(None, alias="parentName")
    ancestors: str
    dept_name: str = Field(alias="deptName")
    dept_category: str | None = Field(None, alias="deptCategory")
    order_num: int = Field(alias="orderNum")
    leader: int | str | None = None
    leader_name: str | None = Field(None, alias="leaderName")
    phone: str | None = None
    email: str | None = None
    status: str
    create_time: str | None = Field(None, alias="createTime")
    children: list[DeptResponse] = Field(default_factory=list)

    @classmethod
    def from_view(cls, view: DeptView) -> DeptResponse:
        return cls(
            dept_id=serialize_long(view.id),
            parent_id=serialize_long(view.parent_id),
            parent_name=view.parent_name,
            ancestors=view.ancestors,
            dept_name=view.dept_name,
            dept_category=view.dept_category,
            order_num=view.order_num,
            leader=serialize_long(view.leader),
            leader_name=view.leader_name,
            phone=view.phone,
            email=view.email,
            status=view.status,
            create_time=format_datetime(view.created_at),
        )

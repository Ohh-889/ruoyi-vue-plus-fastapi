"""岗位管理页那棵部门树的节点。

和部门模块自己那份长得一样，重新声明一遍的理由见 `dept_tree_query.py`。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import serialize_long
from app.modules.dept.service import DeptTreeNode


class DeptTreeResponse(BaseModel):
    """对齐 RuoYi Hutool Tree 的部门下拉树节点。

    叶子节点不发 `children`（接口上开了 `response_model_exclude_none`），Hutool 那边也是只有
    非空才 `setChildren`。
    """

    model_config = ConfigDict(populate_by_name=True)

    id: int | str
    parent_id: int | str = Field(alias="parentId")
    label: str
    weight: int
    disabled: bool
    children: list[DeptTreeResponse] | None = None

    @classmethod
    def from_node(cls, node: DeptTreeNode) -> DeptTreeResponse:
        return cls(
            id=serialize_long(node.id),
            parent_id=serialize_long(node.parent_id),
            label=node.label,
            weight=node.weight,
            disabled=node.disabled,
            children=[cls.from_node(child) for child in node.children] or None,
        )

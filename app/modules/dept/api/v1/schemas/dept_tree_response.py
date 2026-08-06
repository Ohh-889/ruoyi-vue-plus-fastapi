"""部门下拉树的节点。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import serialize_long
from app.modules.dept.service import DeptTreeNode


class DeptTreeResponse(BaseModel):
    """对齐 RuoYi Hutool Tree 的部门下拉树节点。

    叶子节点不发 `children`（接口上开了 `response_model_exclude_none`），Hutool 那边也是
    只有非空才 `setChildren`。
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

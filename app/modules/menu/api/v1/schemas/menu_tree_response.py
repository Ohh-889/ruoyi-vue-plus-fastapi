"""菜单下拉树的节点。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import serialize_long
from app.modules.menu.tree import MenuTreeNode


class MenuTreeResponse(BaseModel):
    """菜单下拉树节点，对齐 RuoYi 用 Hutool Tree 拼出来的那几个键。

    叶子节点不发 `children`（接口上开了 `response_model_exclude_none`），Hutool 那边也是
    只有非空才 `setChildren`。
    """

    model_config = ConfigDict(populate_by_name=True)

    id: int | str
    parent_id: int | str = Field(alias="parentId")
    label: str
    weight: int
    menu_type: str = Field(alias="menuType")
    icon: str
    visible: str
    status: str
    children: list[MenuTreeResponse] | None = None

    @classmethod
    def from_node(cls, node: MenuTreeNode) -> MenuTreeResponse:
        return cls(
            id=serialize_long(node.id),
            parent_id=serialize_long(node.parent_id),
            label=node.label,
            weight=node.weight,
            menu_type=node.menu_type,
            icon=node.icon,
            visible=node.visible,
            status=node.status,
            children=[cls.from_node(child) for child in node.children] or None,
        )

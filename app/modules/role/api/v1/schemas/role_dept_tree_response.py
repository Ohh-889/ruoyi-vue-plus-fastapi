"""角色数据权限那棵部门树。

节点结构和部门模块自己那份长得一样，重新声明一遍是因为那份是部门模块对它调用方的契约，跟着
它变等于把两个模块的发版绑死。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import serialize_long
from app.modules.dept.service import DeptTreeNode
from app.modules.role.service import RoleDeptTree


class DeptTreeNodeResponse(BaseModel):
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
    children: list[DeptTreeNodeResponse] | None = None

    @classmethod
    def from_node(cls, node: DeptTreeNode) -> DeptTreeNodeResponse:
        return cls(
            id=serialize_long(node.id),
            parent_id=serialize_long(node.parent_id),
            label=node.label,
            weight=node.weight,
            disabled=node.disabled,
            children=[cls.from_node(child) for child in node.children] or None,
        )


class RoleDeptTreeResponse(BaseModel):
    """`GET /system/role/deptTree/{roleId}` 的响应，对应 RuoYi 的 DeptTreeSelectVo。

    `checkedKeys` 里只有该勾中的节点：角色开着"部门树选择项关联显示"时不含父节点，父节点由
    前端按子节点自己算，否则它下面没授权的兄弟节点会被一起勾上。
    """

    model_config = ConfigDict(populate_by_name=True)

    checked_keys: list[int | str] = Field(alias="checkedKeys")
    depts: list[DeptTreeNodeResponse]

    @classmethod
    def from_tree(cls, tree: RoleDeptTree) -> RoleDeptTreeResponse:
        return cls(
            checked_keys=[serialize_long(dept_id) for dept_id in tree.checked_keys],
            depts=[DeptTreeNodeResponse.from_node(node) for node in tree.depts],
        )

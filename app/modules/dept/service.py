"""部门模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime

from app.modules.dept.repository import DeptRepository
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class DeptTreeCriteria:
    """部门树的筛选条件，与 HTTP 查询参数解耦。"""

    dept_id: int | None = None
    parent_id: int | None = None
    dept_name: str | None = None
    dept_category: str | None = None
    status: Status | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    belong_dept_id: int | None = None


@dataclass(slots=True)
class DeptTreeNode:
    """部门下拉树节点。"""

    id: int
    parent_id: int
    label: str
    weight: int
    disabled: bool
    children: list[DeptTreeNode] = field(default_factory=list)


class DeptService:
    def __init__(self, repository: DeptRepository) -> None:
        self._repository = repository

    async def name_of(self, dept_id: int | None) -> str:
        """部门名，没有部门或者部门已删除都返回空串。

        不抛异常：调用它的是登录流程，为一个只用来显示的名字让人登不进来不值当。
        用户的 dept_id 本来就允许为空（管理员建号时可以不选部门）。
        """
        if dept_id is None:
            return ""
        return await self._repository.find_name(dept_id) or ""

    async def subtree_ids(self, dept_id: int) -> list[int]:
        """用户、岗位等列表按部门筛选时使用，结果包含传入部门自己。"""
        return await self._repository.find_subtree_ids(dept_id)

    async def names_of(self, dept_ids: Collection[int]) -> dict[int, str]:
        """批量取得部门名，已删除或不存在的部门不出现在结果里。"""
        return await self._repository.find_names(dept_ids)

    async def tree(self, criteria: DeptTreeCriteria) -> list[DeptTreeNode]:
        """查询部门并构造支持筛选结果缺失父节点的多根树。"""
        dept_ids = None
        if criteria.belong_dept_id is not None:
            dept_ids = await self._repository.find_subtree_ids(criteria.belong_dept_id)

        depts = await self._repository.find_for_tree(
            dept_id=criteria.dept_id,
            parent_id=criteria.parent_id,
            dept_name=criteria.dept_name,
            dept_category=criteria.dept_category,
            status=criteria.status,
            created_from=criteria.created_from,
            created_to=criteria.created_to,
            dept_ids=dept_ids,
        )
        nodes = {
            dept.id: DeptTreeNode(
                id=dept.id,
                parent_id=dept.parent_id,
                label=dept.dept_name,
                weight=dept.order_num,
                disabled=dept.status == Status.DISABLED,
            )
            for dept in depts
        }
        roots: list[DeptTreeNode] = []
        for dept in depts:
            node = nodes[dept.id]
            parent = nodes.get(dept.parent_id)
            if parent is None:
                roots.append(node)
            else:
                parent.children.append(node)
        return roots

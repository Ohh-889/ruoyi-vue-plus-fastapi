"""部门模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。"""

from __future__ import annotations

from app.modules.dept.repository import DeptRepository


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

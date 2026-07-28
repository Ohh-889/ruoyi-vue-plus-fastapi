"""部门模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class DeptError(Exception):
    """部门模块的业务异常基类。"""


class DeptCycle(DeptError):
    """把部门挂到了自己身上，或者挂到了自己的子孙下面。

    成环之后按 ancestors 查子树会漏掉一整支，拼树形结构的接口会无限递归，两处都不报错。
    """

    def __init__(self, dept_id: int | None) -> None:
        super().__init__(f"部门 {dept_id} 不能挂到自己或自己的子孙下面")
        self.dept_id = dept_id


# 由 app/main.py 在启动时登记进全局映射表。
#
# 409 而不是 400：请求本身没毛病，是它和当前这棵树的形状冲突，换个时间换棵树就合法了。
DEPT_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    DeptCycle: ErrorMapping(HTTPStatus.CONFLICT, "不能把部门移动到它自己的下级里"),
}

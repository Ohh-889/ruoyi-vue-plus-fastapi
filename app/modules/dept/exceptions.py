"""部门模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。异常消息里带着部门 id 和名字，那只进
日志；对外文案是固定句子。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class DeptError(Exception):
    """部门模块的业务异常基类。"""


class DeptNotFound(DeptError):
    """部门 id 在库里没有对应的行，或者那一行已经被软删除。"""

    def __init__(self, dept_id: int) -> None:
        super().__init__(f"部门不存在：{dept_id}")
        self.dept_id = dept_id


class DeptCycle(DeptError):
    """把部门挂到了自己身上，或者挂到了自己的子孙下面。

    成环之后按 ancestors 查子树会漏掉一整支，拼树形结构的接口会无限递归，两处都不报错。
    """

    def __init__(self, dept_id: int | None) -> None:
        super().__init__(f"部门 {dept_id} 不能挂到自己或自己的子孙下面")
        self.dept_id = dept_id


class DeptParentIsSelf(DeptError):
    """上级部门选了自己。是 DeptCycle 的一个特例，单独分出来才给得出说得清的文案。"""

    def __init__(self, dept_id: int) -> None:
        super().__init__(f"部门 {dept_id} 不能把自己当上级")
        self.dept_id = dept_id


class DeptNameDuplicated(DeptError):
    """同一个上级下已经有同名部门了。"""

    def __init__(self, dept_name: str, parent_id: int) -> None:
        super().__init__(f"上级部门 {parent_id} 下已存在部门：{dept_name}")
        self.dept_name = dept_name
        self.parent_id = parent_id


class ParentDeptDisabled(DeptError):
    """上级部门是停用状态，挂上去的新部门一建出来就是不可用的。"""

    def __init__(self, parent_id: int) -> None:
        super().__init__(f"上级部门 {parent_id} 已停用")
        self.parent_id = parent_id


class DeptHasNormalChildren(DeptError):
    """要停用的部门下面还有没停用的子部门。"""

    def __init__(self, dept_id: int) -> None:
        super().__init__(f"部门 {dept_id} 下还有未停用的子部门")
        self.dept_id = dept_id


class DeptHasChildren(DeptError):
    """还有子部门挂在下面，删掉这一条会让子部门变成孤儿。"""

    def __init__(self, dept_id: int) -> None:
        super().__init__(f"部门 {dept_id} 下还有子部门")
        self.dept_id = dept_id


class DeptHasUsers(DeptError):
    """部门下还有用户。停用和删除都拦这一条。"""

    def __init__(self, dept_id: int) -> None:
        super().__init__(f"部门 {dept_id} 下还有用户")
        self.dept_id = dept_id


class DeptHasPosts(DeptError):
    """部门下还有岗位。"""

    def __init__(self, dept_id: int) -> None:
        super().__init__(f"部门 {dept_id} 下还有岗位")
        self.dept_id = dept_id


class DeptDataScopeDenied(DeptError):
    """这个部门不在当前账号的数据权限范围内，对应 RuoYi 的"没有权限访问部门数据！"。

    和"不存在"不分开：分开等于告诉调用方"这个 id 是有的，只是你看不到"，能被拿来枚举别的部门。
    RuoYi 的 `checkDeptDataScope` 也是两种情况报同一句话。
    """

    def __init__(self, dept_id: int) -> None:
        super().__init__(f"部门 {dept_id} 不在当前账号的数据权限范围内")
        self.dept_id = dept_id


class DefaultDeptProtected(DeptError):
    """删的是初始数据里那个默认部门。"""

    def __init__(self, dept_id: int) -> None:
        super().__init__(f"默认部门 {dept_id} 不允许删除")
        self.dept_id = dept_id


# 由 app/main.py 在启动时登记进全局映射表。
#
# 除了"不存在"，其余都是 409：请求本身没毛病，是它和当前这棵树的形状、或者和树上挂着的人、
# 岗位冲突，把那边的数据挪走之后同一个请求就能过。
DEPT_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    DeptNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "部门不存在"),
    # 403 而不是 404：请求本身没毛病，是这个账号的数据范围够不着这一条。
    DeptDataScopeDenied: ErrorMapping(HTTPStatus.FORBIDDEN, "没有权限访问部门数据"),
    DeptCycle: ErrorMapping(HTTPStatus.CONFLICT, "不能把部门移动到它自己的下级里"),
    DeptParentIsSelf: ErrorMapping(HTTPStatus.CONFLICT, "上级部门不能选择自己"),
    DeptNameDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "同级下已存在同名部门"),
    ParentDeptDisabled: ErrorMapping(HTTPStatus.CONFLICT, "上级部门已停用，不允许新增下级"),
    DeptHasNormalChildren: ErrorMapping(HTTPStatus.CONFLICT, "该部门下还有未停用的子部门"),
    DeptHasChildren: ErrorMapping(HTTPStatus.CONFLICT, "存在下级部门，不允许删除"),
    DeptHasUsers: ErrorMapping(HTTPStatus.CONFLICT, "部门下存在用户，不允许操作"),
    DeptHasPosts: ErrorMapping(HTTPStatus.CONFLICT, "部门下存在岗位，不允许删除"),
    DefaultDeptProtected: ErrorMapping(HTTPStatus.CONFLICT, "默认部门不允许删除"),
}

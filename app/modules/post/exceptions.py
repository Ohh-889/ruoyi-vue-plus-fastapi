"""岗位模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。异常消息里带着冲突的岗位名和编码，
那只进日志；对外文案是固定句子。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class PostError(Exception):
    """岗位模块的业务异常基类。"""


class PostNotFound(PostError):
    """岗位 id 在库里没有对应的行。"""

    def __init__(self, post_id: int) -> None:
        super().__init__(f"岗位不存在：{post_id}")
        self.post_id = post_id


class PostNameDuplicated(PostError):
    """同一个部门下已经有同名岗位了。"""

    def __init__(self, post_name: str, dept_id: int) -> None:
        super().__init__(f"部门 {dept_id} 下已存在岗位：{post_name}")
        self.post_name = post_name
        self.dept_id = dept_id


class PostCodeDuplicated(PostError):
    """岗位编码被别的岗位占了。

    编码在整个租户内唯一，不只是部门内：它是岗位在导入数据和对接接口里的标识，两个部门配出
    同一个编码之后没人分得清那批数据说的是哪一个。
    """

    def __init__(self, post_code: str) -> None:
        super().__init__(f"岗位编码已存在：{post_code}")
        self.post_code = post_code


class PostAssignedToUser(PostError):
    """还有用户挂着这个岗位，删不掉。"""

    def __init__(self, post_id: int, post_name: str) -> None:
        super().__init__(f"岗位 {post_name}（{post_id}）已分配给用户")
        self.post_id = post_id
        self.post_name = post_name


class PostDisableRejected(PostError):
    """还有用户挂着这个岗位，不让停用。

    和删除分成两个异常是因为对外文案不一样：操作者点的是"停用"，回一句"不允许删除"会让他
    以为自己点错了按钮。
    """

    def __init__(self, post_id: int, post_name: str) -> None:
        super().__init__(f"岗位 {post_name}（{post_id}）下还有已分配的用户")
        self.post_id = post_id
        self.post_name = post_name


# 由 app/main.py 在启动时登记进全局映射表。
#
# 除了"不存在"，其余都是 409：请求本身合法，是和库里已有的数据冲突，把那边的岗位改名、或者
# 先把人从岗位上摘下来，同一个请求就能过。
POST_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    PostNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "岗位不存在"),
    PostNameDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "同一部门下已存在同名岗位"),
    PostCodeDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "岗位编码已存在"),
    PostAssignedToUser: ErrorMapping(HTTPStatus.CONFLICT, "岗位已分配用户，不允许删除"),
    PostDisableRejected: ErrorMapping(HTTPStatus.CONFLICT, "岗位下存在已分配用户，不允许停用"),
}

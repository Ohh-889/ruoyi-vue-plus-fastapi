"""角色模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class RoleError(Exception):
    """角色模块的业务异常基类。"""


class RoleNotFound(RoleError):
    """角色 id 在库里没有对应的行，或者那一行已经被软删除。"""

    def __init__(self, role_id: int) -> None:
        super().__init__(f"角色不存在：{role_id}")
        self.role_id = role_id


# 由 app/main.py 在启动时登记进全局映射表。
ROLE_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 404：角色 id 在路径上，指向的东西不存在。
    RoleNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "角色不存在"),
}

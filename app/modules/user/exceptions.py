"""用户模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class UserError(Exception):
    """用户模块的业务异常基类。"""


class UserDisabled(UserError):
    """账号被停用，不允许登录。"""

    def __init__(self, username: str) -> None:
        super().__init__(f"账号已停用：{username}")
        self.username = username


# 由 app/main.py 在启动时登记进全局映射表。
# 403 而不是 401，凭据本身是对的，重新登录一次也没有意义。
USER_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    UserDisabled: ErrorMapping(HTTPStatus.FORBIDDEN, "账号已停用，请联系管理员"),
}

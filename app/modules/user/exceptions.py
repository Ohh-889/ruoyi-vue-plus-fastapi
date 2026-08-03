"""用户模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.codes import Code
from app.core.exceptions import ErrorMapping


class UserError(Exception):
    """用户模块的业务异常基类。"""


class BadCredentials(UserError):
    """账号不存在，或者密码不对。

    两种情况共用一个异常，异常消息里也不区分。分成两个的话，调用方总有一天会按类型给出
    不同的文案，那就等于对外提供了一个枚举账号名的接口。
    """

    def __init__(self, username: str) -> None:
        super().__init__(f"账号或密码错误：{username}")
        self.username = username


class EmailNotRegistered(UserError):
    """租户下没有用这个邮箱的账号。

    和 `BadCredentials` 分开、文案也直说，是因为走到这一步的人已经验过邮箱验证码，
    他收得到那个邮箱的信，"有没有注册过"不是他不知道的事。
    """

    def __init__(self, email: str) -> None:
        super().__init__(f"邮箱没有对应的账号：{email}")
        self.email = email


class PhoneNotRegistered(UserError):
    """租户下没有用这个手机号的账号。

    和 `BadCredentials` 分开、文案也直说，理由同 `EmailNotRegistered`：走到这一步的人
    已经验过短信验证码。
    """

    def __init__(self, phone: str) -> None:
        super().__init__(f"手机号没有对应的账号：{phone}")
        self.phone = phone


class UserNotFound(UserError):
    """按 id 找不到用户。账号在令牌发出去之后被删掉时会走到这里。"""

    def __init__(self, user_id: int) -> None:
        super().__init__(f"用户不存在：{user_id}")
        self.user_id = user_id


class NotSuperAdmin(UserError):
    """这个账号不是超管，不能做只有超管能做的事。

    角色模块落地前的过渡判定，只认 `id == SUPER_ADMIN_ID`，见 `UserService.ensure_super_admin`。
    """

    def __init__(self, user_id: int) -> None:
        super().__init__(f"账号不是超级管理员：{user_id}")
        self.user_id = user_id


class UserDisabled(UserError):
    """账号被停用，不允许登录。"""

    def __init__(self, username: str) -> None:
        super().__init__(f"账号已停用：{username}")
        self.username = username


class UsernameTaken(UserError):
    """租户内已经有这个账号名了。"""

    def __init__(self, username: str) -> None:
        super().__init__(f"账号名已被占用：{username}")
        self.username = username


# 由 app/main.py 在启动时登记进全局映射表。
USER_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 401，且不给业务码。前端拿到它只是把 msg 弹在登录表单上；给 8888 会让登录页自己触发
    # 一次"跳登录页"。文案和异常一样不说是账号错还是密码错。
    BadCredentials: ErrorMapping(HTTPStatus.UNAUTHORIZED, "账号或密码错误"),
    # 同样是 401 不带业务码。文案直说是邮箱没注册，理由见异常本身。
    EmailNotRegistered: ErrorMapping(HTTPStatus.UNAUTHORIZED, "该邮箱没有对应的账号"),
    PhoneNotRegistered: ErrorMapping(HTTPStatus.UNAUTHORIZED, "该手机号没有对应的账号"),
    # 令牌指向的账号已经没了，续签也救不回来，只能重新登录，所以给 LOGOUT 让前端直接跳。
    UserNotFound: ErrorMapping(
        HTTPStatus.UNAUTHORIZED, "登录状态已失效，请重新登录", code=Code.LOGOUT
    ),
    # 403 而不是 401，凭据本身是对的，重新登录一次也没有意义。
    UserDisabled: ErrorMapping(HTTPStatus.FORBIDDEN, "账号已停用，请联系管理员"),
    # 403 同理：登录状态没问题，是这个账号不够格。不给业务码，前端弹 msg 就够了。
    NotSuperAdmin: ErrorMapping(HTTPStatus.FORBIDDEN, "没有权限执行该操作"),
    # 409：请求本身合法，是和库里已有的数据冲突。文案不说"该账号已注册"，那等于给外部
    # 提供了一个枚举账号名的接口。
    UsernameTaken: ErrorMapping(HTTPStatus.CONFLICT, "账号名不可用，请换一个"),
}

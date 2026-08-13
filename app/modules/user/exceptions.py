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


class SessionUserGone(UserError):
    """令牌指向的账号已经不在了。账号在令牌发出去之后被删掉时会走到这里。"""

    def __init__(self, user_id: int) -> None:
        super().__init__(f"登录的账号已不存在：{user_id}")
        self.user_id = user_id


class UserDataScopeDenied(UserError):
    """这个账号不在当前操作者的数据权限范围内，对应 RuoYi 的"没有权限访问用户数据！"。

    和 `UserNotFound` 分成两个，但对外说的不是同一件事：这条回 403，而"看不见"和"不存在"在
    判定那一步就已经合并了（`UserRepository.count_visible` 两种情况都是 0），所以它也拿不来
    枚举别人的账号。
    """

    def __init__(self, user_id: int) -> None:
        super().__init__(f"用户 {user_id} 不在当前账号的数据权限范围内")
        self.user_id = user_id


class UserNotFound(UserError):
    """管理端按 id 找不到用户。

    和 `SessionUserGone` 分成两个：那个说的是"发起请求的人没了"，对外是 401 加强制登出；
    这个说的是"他要看的那个人没了"，对外只是 404。共用一个的话，管理员点开一个已被删掉的
    用户，自己会被踢回登录页。
    """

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


class PhoneTaken(UserError):
    """租户内已经有账号用着这个手机号了。"""

    def __init__(self, phone: str) -> None:
        super().__init__(f"手机号已被占用：{phone}")
        self.phone = phone


class EmailTaken(UserError):
    """租户内已经有账号用着这个邮箱了。"""

    def __init__(self, email: str) -> None:
        super().__init__(f"邮箱已被占用：{email}")
        self.email = email


class SuperAdminUserProtected(UserError):
    """超级管理员账号不允许被改、被停、被删。

    改掉它等于把唯一一个进得了后台的人锁在门外，而且没有任何一条路能救回来。
    """

    def __init__(self, user_id: int) -> None:
        super().__init__(f"不允许操作超级管理员用户：{user_id}")
        self.user_id = user_id


class SelfDeletionRejected(UserError):
    """不许把自己删掉。这次请求是靠这个账号放行的，删完他就再也进不来了。"""

    def __init__(self, user_id: int) -> None:
        super().__init__(f"当前用户不能删除：{user_id}")
        self.user_id = user_id


class OldPasswordMismatch(UserError):
    """个人中心改密码时，给的旧密码对不上。"""

    def __init__(self, user_id: int) -> None:
        super().__init__(f"旧密码不正确：{user_id}")
        self.user_id = user_id


class PasswordUnchanged(UserError):
    """新密码和现在这个一样，改了等于没改。"""

    def __init__(self, user_id: int) -> None:
        super().__init__(f"新密码与旧密码相同：{user_id}")
        self.user_id = user_id


class AvatarTypeRejected(UserError):
    """传上来的头像不是认得的图片格式。"""

    def __init__(self, original_name: str) -> None:
        super().__init__(f"不是支持的头像格式：{original_name}")
        self.original_name = original_name


class UnknownRoleAssigned(UserError):
    """勾中的角色里有不存在的。"""

    def __init__(self, role_id: int) -> None:
        super().__init__(f"角色不存在：{role_id}")
        self.role_id = role_id


class UnknownPostAssigned(UserError):
    """勾中的岗位里有不存在的。"""

    def __init__(self, post_id: int) -> None:
        super().__init__(f"岗位不存在：{post_id}")
        self.post_id = post_id


class SuperAdminRoleNotAssignable(UserError):
    """普通账号不能挂超管角色。

    挂上去的账号立刻拿到全部权限，而做这件事只需要"能编辑用户"。
    """

    def __init__(self, user_id: int) -> None:
        super().__init__(f"不允许为普通用户分配超级管理员角色：{user_id}")
        self.user_id = user_id


# 由 app/main.py 在启动时登记进全局映射表。
USER_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 401，且不给业务码。前端拿到它只是把 msg 弹在登录表单上；给 8888 会让登录页自己触发
    # 一次"跳登录页"。文案和异常一样不说是账号错还是密码错。
    BadCredentials: ErrorMapping(HTTPStatus.UNAUTHORIZED, "账号或密码错误"),
    # 同样是 401 不带业务码。文案直说是邮箱没注册，理由见异常本身。
    EmailNotRegistered: ErrorMapping(HTTPStatus.UNAUTHORIZED, "该邮箱没有对应的账号"),
    PhoneNotRegistered: ErrorMapping(HTTPStatus.UNAUTHORIZED, "该手机号没有对应的账号"),
    # 令牌指向的账号已经没了，续签也救不回来，只能重新登录，所以给 LOGOUT 让前端直接跳。
    SessionUserGone: ErrorMapping(
        HTTPStatus.UNAUTHORIZED, "登录状态已失效，请重新登录", code=Code.LOGOUT
    ),
    # 管理端点开的那个人不在了。不给业务码，前端弹 msg 就够了。
    UserNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "用户不存在"),
    # 403 而不是 404：请求本身没毛病，是这个账号的数据范围够不着那个人。
    UserDataScopeDenied: ErrorMapping(HTTPStatus.FORBIDDEN, "没有权限访问用户数据"),
    # 403 而不是 401，凭据本身是对的，重新登录一次也没有意义。
    UserDisabled: ErrorMapping(HTTPStatus.FORBIDDEN, "账号已停用，请联系管理员"),
    # 403 同理：登录状态没问题，是这个账号不够格。不给业务码，前端弹 msg 就够了。
    NotSuperAdmin: ErrorMapping(HTTPStatus.FORBIDDEN, "没有权限执行该操作"),
    # 409：请求本身合法，是和库里已有的数据冲突。文案不说"该账号已注册"，那等于给外部
    # 提供了一个枚举账号名的接口。
    UsernameTaken: ErrorMapping(HTTPStatus.CONFLICT, "账号名不可用，请换一个"),
    # 这两条和账号名不同，只出现在登录之后的管理接口上，能看到它们的人本来就看得到用户列表，
    # 所以文案可以直说是哪一项重复了。
    PhoneTaken: ErrorMapping(HTTPStatus.CONFLICT, "手机号码已存在"),
    EmailTaken: ErrorMapping(HTTPStatus.CONFLICT, "邮箱账号已存在"),
    # 403：请求本身合法、这个人也确实有编辑用户的权限，是这几个对象不允许这么动。
    SuperAdminUserProtected: ErrorMapping(HTTPStatus.FORBIDDEN, "不允许操作超级管理员用户"),
    SelfDeletionRejected: ErrorMapping(HTTPStatus.FORBIDDEN, "当前用户不能删除"),
    SuperAdminRoleNotAssignable: ErrorMapping(
        HTTPStatus.FORBIDDEN, "不允许为普通用户分配超级管理员角色"
    ),
    # 400 而不是 401：他的令牌是好的，不对的是请求体里那个旧密码。给 401 会被前端的拦截器
    # 当成登录失效，直接把正在改密码的人踢回登录页。
    OldPasswordMismatch: ErrorMapping(HTTPStatus.BAD_REQUEST, "旧密码不正确"),
    # 文案把认的格式列全，用户才知道该换成什么再传一次。
    AvatarTypeRejected: ErrorMapping(
        HTTPStatus.BAD_REQUEST, "头像只支持 bmp、gif、jpg、jpeg、png 格式"
    ),
    PasswordUnchanged: ErrorMapping(HTTPStatus.BAD_REQUEST, "新密码不能与旧密码相同"),
    # 400 而不是 404：找不到的不是请求的那个用户，是请求体里带的关联 id，这条请求本身有问题。
    UnknownRoleAssigned: ErrorMapping(HTTPStatus.BAD_REQUEST, "选中的角色不存在，请刷新后重试"),
    UnknownPostAssigned: ErrorMapping(HTTPStatus.BAD_REQUEST, "选中的岗位不存在，请刷新后重试"),
}

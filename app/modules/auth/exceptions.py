"""认证模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.codes import Code
from app.core.exceptions import ErrorMapping


class AuthError(Exception):
    """认证模块的业务异常基类。"""


class RegistrationDisabled(AuthError):
    """这个部署没有开放自助注册。"""

    def __init__(self) -> None:
        super().__init__("自助注册未开启")


class AccountLocked(AuthError):
    """这个身份连续输错太多次，锁定期内不再受理。

    锁的是"租户 + 这次填的身份"，不是数据库里的账号状态：计数只在 redis 里，到期自动解锁，
    管理员不用去解锁。被停用的账号走的是 `UserDisabled`，两回事。
    """

    def __init__(self, identity: str, lock_minutes: int) -> None:
        super().__init__(f"{identity} 连续输错过多，已锁定 {lock_minutes} 分钟")
        self.identity = identity
        self.lock_minutes = lock_minutes
        # 一定要告诉用户等多久。只说"请稍后再试"的话，他不知道是等一分钟还是等到明天，
        # 只能反复重试 —— 而每次重试都在续这个锁的命。identity 不进文案，那是他自己填的。
        self.public_message = f"登录失败次数过多，请 {lock_minutes} 分钟后再试"


class NotAuthenticated(AuthError):
    """请求没带令牌，或者令牌服务端不认：登出过、续签时被换掉、伪造的。"""


class AccessTokenExpired(AuthError):
    """访问令牌过了有效期。这次登录本身还在，拿刷新令牌能换一张新的。"""


class AccessTokenRotated(NotAuthenticated):
    """这张访问令牌被续签换掉了。人还登着，只是手里这张不是最新的那张。

    继承 NotAuthenticated，HTTP 上两者一样：换它的那张刷新令牌已经用掉了，拿旧令牌来的
    请求只能重新登录。分出一个类型是给长连接用的——连接断在"被换掉"上时前端该拿新令牌
    重连，断在"被登出"上时该停下，两者在 redis 里都表现为"查不到"。
    """


class DeviceKicked(NotAuthenticated):
    """这台设备被下线了：用户自己在别处点的，或者登录设备数超了上限被挤掉。

    继承 NotAuthenticated 拿同一个业务码（前端跳登录页）。单开一个类型只为了换一句文案：
    "登录状态已失效"会让用户以为系统抽风，而这件事是有原因的，说出来他才知道该怎么办。
    """


class SessionIdle(NotAuthenticated):
    """这条会话闲置太久，已经作废（`AUTH_IDLE_TIMEOUT_MINUTES`）。

    继承 NotAuthenticated 拿同一个业务码（前端跳登录页）。手里的刷新令牌一起没了，续签也
    换不回来 —— 闲置超时要的就是重新输一次密码。
    """


class InvalidRefreshToken(AuthError):
    """刷新令牌不存在、已过期，或者已经用过一次。"""


class ClientIdMismatch(AuthError):
    """连接方报的 clientId 不是当初签发这张令牌的那个端。"""


# 由 app/main.py 在启动时登记进全局映射表。
#
# 带业务码的三个都是 401，靠业务码分岔，前端 skyroc-admin 的 .env 按码配着两条完全不同的路。
# 一个裸 401 分不出"续签一下就能过"和"必须重新登录"。
AUTH_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 403 而不是 404：接口是在的，是这个部署不允许这么用。回 404 会让前端和运维先去怀疑
    # 路由配错了。
    RegistrationDisabled: ErrorMapping(HTTPStatus.FORBIDDEN, "当前系统没有开启注册功能"),
    # 429 而不是 401：凭据对不对已经不重要了，是这个身份最近错得太多，等一会儿再来就行。
    # 真正发出去的文案带着还要等几分钟，见 AccountLocked.public_message，这句只是兜底。
    AccountLocked: ErrorMapping(HTTPStatus.TOO_MANY_REQUESTS, "登录失败次数过多，请稍后再试"),
    # 8888：前端直接跳登录页，不打扰用户。
    NotAuthenticated: ErrorMapping(
        HTTPStatus.UNAUTHORIZED, "登录状态已失效，请重新登录", code=Code.LOGOUT
    ),
    # 同样是 8888 跳登录页，只是把原因说清楚。放在 NotAuthenticated 之外单列一条，是因为
    # 映射表按类型精确匹配之后才回退到基类，不写这条就会拿到基类那句通用文案。
    DeviceKicked: ErrorMapping(
        HTTPStatus.UNAUTHORIZED, "该设备已被下线，请重新登录", code=Code.LOGOUT
    ),
    # 同上，单列一条只为把原因说清楚：用户离开太久这件事说出来，他才不会以为是系统抽风。
    SessionIdle: ErrorMapping(
        HTTPStatus.UNAUTHORIZED, "长时间未操作，请重新登录", code=Code.LOGOUT
    ),
    # 9999：前端自动续签并重放这次请求，用户无感。
    AccessTokenExpired: ErrorMapping(
        HTTPStatus.UNAUTHORIZED, "登录已过期", code=Code.TOKEN_EXPIRED
    ),
    # 续签失败必须给 8888，不能给 9999。给 9999 的话前端会拿它去续签，而失败的正是续签接口
    # 本身，它自己触发自己，无限重试。
    InvalidRefreshToken: ErrorMapping(
        HTTPStatus.UNAUTHORIZED, "登录状态已失效，请重新登录", code=Code.LOGOUT
    ),
    # 目前只有 WebSocket 握手会抛它，走的是关闭帧不是 HTTP 响应。这条是防止哪天有 HTTP
    # 入口复用同一个用例时掉进 500，所以不给业务码：真到了那天，前端弹 msg 就够了。
    ClientIdMismatch: ErrorMapping(HTTPStatus.UNAUTHORIZED, "登录状态已失效，请重新登录"),
}

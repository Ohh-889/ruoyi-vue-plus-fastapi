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


class UnsupportedGrantType(AuthError):
    """请求要的登录方式这个接口没有实现。

    和 `GrantTypeNotAllowed` 不是一回事：那个是客户端没开通，这个是整个服务端还没这条路。
    """

    def __init__(self, grant_type: str) -> None:
        super().__init__(f"未实现的授权类型：{grant_type}")
        self.grant_type = grant_type


class NotAuthenticated(AuthError):
    """请求没带令牌，或者令牌服务端不认：登出过、续签时被换掉、伪造的。"""


class AccessTokenExpired(AuthError):
    """访问令牌过了有效期。这次登录本身还在，拿刷新令牌能换一张新的。"""


class InvalidRefreshToken(AuthError):
    """刷新令牌不存在、已过期，或者已经用过一次。"""


# 由 app/main.py 在启动时登记进全局映射表。
#
# 下面三个都是 401，靠业务码分岔，前端 skyroc-admin 的 .env 按码配着两条完全不同的路。
# 一个裸 401 分不出"续签一下就能过"和"必须重新登录"。
AUTH_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 403 而不是 404：接口是在的，是这个部署不允许这么用。回 404 会让前端和运维先去怀疑
    # 路由配错了。
    RegistrationDisabled: ErrorMapping(HTTPStatus.FORBIDDEN, "当前系统没有开启注册功能"),
    # 400：字段格式没问题，是这个值服务端接不了。文案里不列支持哪些类型，那属于接口文档。
    UnsupportedGrantType: ErrorMapping(HTTPStatus.BAD_REQUEST, "不支持的授权类型"),
    # 8888：前端直接跳登录页，不打扰用户。
    NotAuthenticated: ErrorMapping(
        HTTPStatus.UNAUTHORIZED, "登录状态已失效，请重新登录", code=Code.LOGOUT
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
}

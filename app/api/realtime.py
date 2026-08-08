"""WebSocket 和 SSE 共用的握手认证适配。

把 auth 模块的会话翻译成基础设施认识的 ``RealtimePrincipal``，以及把 auth 的异常翻译成
"要不要重连"这两种。两种传输的握手规则必须完全一致 —— 同一个前端会按网关能力在两者之间
切换，规则不一致会变成"换个传输就登不上"。
"""

from __future__ import annotations

from functools import lru_cache

from fastapi import Request, WebSocket

from app.infra.realtime import (
    CredentialStale,
    RealtimePrincipal,
    SessionInvalid,
    SessionValidator,
)
from app.modules.auth.exceptions import AccessTokenRotated, AuthError
from app.modules.auth.service import AuthService
from app.modules.auth.session import AuthSession

# 两种握手共用同一套取参逻辑，需要的只是 headers 和 query_params
Handshake = Request | WebSocket


@lru_cache(maxsize=8)
def _allowlist(raw: str) -> frozenset[str]:
    return frozenset(item.strip() for item in raw.split(",") if item.strip())


def allowed_origin(connection: Handshake, raw_allowlist: str) -> bool:
    origin = connection.headers.get("origin")
    if origin is None:
        # 只有浏览器会带 Origin，非浏览器客户端想绕过随手就能绕。这道检查防的是别的站点
        # 用用户的凭据把连接建过来（CSWSH），拦不住也不该拦直连的脚本和移动端。
        return True
    allowed = _allowlist(raw_allowlist)
    return "*" in allowed or origin in allowed


def header_or_query(connection: Handshake, name: str) -> str | None:
    """握手参数一律先看请求头再看查询参数，两者用同一个名字。

    浏览器的 WebSocket 和 EventSource 都不让设请求头，只能走查询参数；非浏览器客户端
    两种都行。查询参数区分大小写，前端用哪种写法这里就得填哪种。
    """
    return connection.headers.get(name) or connection.query_params.get(name)


def credential(connection: Handshake, name: str) -> str | None:
    value = header_or_query(connection, name)
    if value is None:
        return None
    scheme, separator, token = value.partition(" ")
    if separator and scheme.lower() == "bearer":
        return token
    return value


def principal(session: AuthSession) -> RealtimePrincipal:
    return RealtimePrincipal(
        user_id=session.user_id,
        tenant_id=session.tenant_id,
        expires_at=session.expires_at,
        dept_id=session.dept_id,
    )


def session_validator(service: AuthService, token: str) -> SessionValidator:
    """长连接期间定期复核用。仍然拿握手时那张 token 去查。

    用户续签换了新令牌，旧的这张就查不到了，这条连接会被关掉 —— 这是想要的：连接不该
    比签发它的那次登录活得更久。分成两种异常是因为前端的应对相反：被换掉了拿新令牌
    重连，被登出了停下别再连。AccessTokenRotated 是 AuthError 的子类，顺序不能反。
    """

    async def validate() -> RealtimePrincipal:
        try:
            current = await service.resolve(token)
        except AccessTokenRotated as exc:
            raise CredentialStale from exc
        except AuthError as exc:
            raise SessionInvalid from exc
        return principal(current)

    return validate

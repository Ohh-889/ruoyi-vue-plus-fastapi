"""WebSocket 和 SSE 共用的握手认证适配。

把 auth 模块的会话翻译成基础设施认识的 ``RealtimePrincipal``，以及把 auth 的异常翻译成
"要不要重连"这两种。两种传输的握手规则必须完全一致 —— 同一个前端会按网关能力在两者之间
切换，规则不一致会变成"换个传输就登不上"。
"""

from __future__ import annotations

from functools import lru_cache

from fastapi import Request, WebSocket
from fastapi.security.utils import get_authorization_scheme_param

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
    """把配置里逗号分隔的白名单切成集合。

    缓存不是为了扛并发，是因为解析结果没地方常驻：白名单以原始字符串的形式跟着每次调用
    传进来，不缓存就每次握手切一遍。maxsize 按传输种类给，眼下只有 WebSocket 和 SSE
    两个取值，余量留给以后加的传输和测试里换配置的用例。
    """
    return frozenset(item.strip() for item in raw.split(",") if item.strip())


def allowed_origin(connection: Handshake, raw_allowlist: str) -> bool:
    """握手来源在不在白名单里。

    白名单由调用方传原始配置串，这里不自己读 settings：两种传输各有各的一份
    （websocket_allowed_origins / sse_allowed_origins），同一个部署完全可能只把其中
    一种开给第三方站点。

    "*" 表示不限来源，也是默认值。它让本机开发和同源部署不配也能跑，代价是线上忘了改
    就等于这道检查不存在。
    """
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
    """取出握手带的访问令牌，取不到给 None。

    `Bearer x`（请求头的惯例写法）和裸令牌都收。查询参数里没人会写中间那个空格 —— 进 URL
    要编码，前端十有八九不会编 —— 而浏览器的 WebSocket 和 EventSource 只能走查询参数。

    拆分用 `get_authorization_scheme_param`，普通接口那条路上的 `HTTPBearer` 内部用的就是它。
    握手这里不能直接复用 `HTTPBearer`（它要一个 Request，WebSocket 给不出；也只读
    Authorization 头，拿不到查询参数），但"空格算几个、scheme 分不分大小写"这些跟着它走，
    两条路不会因为各拆各的而对同一张令牌给出不同结果。

    别的 scheme 开头的整串原样返回，不当场判无效：这一层只负责剥壳，令牌本身认不认得是
    `AuthService` 的事，提前否掉只会让失败原因变成"格式不对"而不是真实原因。

    剥完为空一律给 None，不给空串 —— 调用方判的是 `if token is None`，回空串会让这道门放行，
    带着空令牌一路走到会话查询。
    """
    raw = header_or_query(connection, name)
    if raw is None:
        return None
    scheme, param = get_authorization_scheme_param(raw)
    if scheme.lower() == "bearer":
        return param or None
    return raw.strip() or None


def principal(session: AuthSession) -> RealtimePrincipal:
    """把 auth 的会话裁成基础设施认识的那四个字段。

    要这层翻译是因为 infra/realtime 不该认识 AuthSession：基础设施反过来依赖业务模块的话，
    连接管理就没法脱开这套 auth 单独测，换个认证方案也得跟着改注册表。

    裁掉的字段里最要紧的是 permissions/roles。那是签发那一刻算出来的快照，而一条长连接能
    活几个小时，拿它判权限会让被改过授权的用户在长连接上一直用着旧的。长连接只需要知道
    "这是谁"，要判权限就走一次普通接口，那条路上的会话是每次请求现取的。
    """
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

"""装配：把 auth 用到的几个模块的用例入口接上，并把配置读成参数。

依赖的是别的模块的 service，不是它们的 repository 或模型。测试里换实现走这里：

    app.dependency_overrides[get_auth_service] = lambda: FakeAuthService()

`CurrentUserDep` 是本模块给外部模块的第二个入口（另一个是 `service.py`）。别的模块要
"当前登录的是谁"就声明它，不要自己去解 Authorization 头：那样令牌格式一改，散在各处的
解析代码要一个个跟着改，漏掉一个就是一条不校验的路。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.deps import RedisDep
from app.config import get_settings
from app.modules.auth.exceptions import NotAuthenticated
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from app.modules.auth.session import AuthSession
from app.modules.captcha.dependencies import CaptchaServiceDep
from app.modules.client.dependencies import ClientServiceDep
from app.modules.tenant.dependencies import TenantServiceDep
from app.modules.user.dependencies import UserServiceDep

# auto_error=False 是为了自己抛 NotAuthenticated。HTTPBearer 默认抛的 HTTPException 走通用
# 处理器，业务码是 "401"，而前端要看到 8888 才会跳登录页。
_bearer = HTTPBearer(auto_error=False, description="登录接口返回的 token")


def get_token_repository(redis: RedisDep) -> TokenRepository:
    refresh_ttl = timedelta(days=get_settings().auth_refresh_token_expire_days)
    return TokenRepository(redis, refresh_ttl=refresh_ttl)


def get_auth_service(
    users: UserServiceDep,
    tenants: TenantServiceDep,
    captcha: CaptchaServiceDep,
    clients: ClientServiceDep,
    tokens: Annotated[TokenRepository, Depends(get_token_repository)],
) -> AuthService:
    settings = get_settings()
    return AuthService(
        users,
        tenants,
        captcha,
        clients,
        tokens,
        register_enabled=settings.register_enabled,
        access_ttl=timedelta(minutes=settings.auth_access_token_expire_minutes),
    )


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """取出 Authorization: Bearer 里的令牌串。没带头、或者 scheme 不是 Bearer 都拿到 None。"""
    if credentials is None:
        raise NotAuthenticated("请求没有携带 Authorization 头")
    return credentials.credentials


BearerTokenDep = Annotated[str, Depends(get_bearer_token)]


async def get_current_session(token: BearerTokenDep, service: AuthServiceDep) -> AuthSession:
    """当前请求是谁。需要登录的接口声明 `CurrentUserDep` 就有了。"""
    return await service.resolve(token)


CurrentUserDep = Annotated[AuthSession, Depends(get_current_session)]

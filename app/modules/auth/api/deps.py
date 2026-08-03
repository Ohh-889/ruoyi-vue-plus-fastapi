"""装配：把 auth 用到的几个模块的用例入口接上，并把配置读成参数。

依赖的是别的模块的 service，不是它们的 repository 或模型。测试里换实现走这里：

    app.dependency_overrides[get_auth_service] = lambda: FakeAuthService()

`CurrentUserDep` 是本模块给外部模块的第二个入口（另一个是 `service.py`）。别的模块要
"当前登录的是谁"就声明它，不要自己去解 Authorization 头：那样令牌格式一改，散在各处的
解析代码要一个个跟着改，漏掉一个就是一条不校验的路。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.deps import RedisDep
from app.config import get_settings
from app.core.operlog.route import client_ip
from app.modules.auth.constants import GrantType
from app.modules.auth.exceptions import NotAuthenticated
from app.modules.auth.journal import Caller, LoginJournal
from app.modules.auth.lockout import LoginLockout
from app.modules.auth.registration import RegistrationService
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from app.modules.auth.session import AuthSession
from app.modules.auth.strategies import EmailLogin, LoginStrategy, PasswordLogin, SmsLogin
from app.modules.captcha.api.deps import CaptchaServiceDep
from app.modules.client.dependencies import ClientServiceDep
from app.modules.emailcode.dependencies import EmailCodeServiceDep
from app.modules.logininfor.dependencies import LoginInfoServiceDep
from app.modules.smscode.dependencies import SmsCodeServiceDep
from app.modules.tenant.dependencies import TenantServiceDep
from app.modules.user.dependencies import UserServiceDep

# auto_error=False 是为了自己抛 NotAuthenticated。HTTPBearer 默认抛的 HTTPException 走通用
# 处理器，业务码是 "401"，而前端要看到 8888 才会跳登录页。
_bearer = HTTPBearer(auto_error=False, description="登录接口返回的 token")


def get_caller(request: Request) -> Caller:
    """这次请求是从哪儿来的，给登录日志用。

    IP 走 operlog 那个取法，X-Forwarded-For 只有开了 OPER_LOG_TRUST_PROXY 才认：一个能被
    伪造的 IP 比没有 IP 更糟。
    """
    return Caller(ip=client_ip(request), user_agent=request.headers.get("user-agent"))


CallerDep = Annotated[Caller, Depends(get_caller)]


def get_token_repository(redis: RedisDep) -> TokenRepository:
    settings = get_settings()
    return TokenRepository(
        redis,
        refresh_ttl=timedelta(days=settings.auth_refresh_token_expire_days),
        access_ttl=timedelta(minutes=settings.auth_access_token_expire_minutes),
    )


def get_login_lockout(redis: RedisDep) -> LoginLockout:
    settings = get_settings()
    return LoginLockout(
        redis,
        max_attempts=settings.auth_max_retry_count,
        lock_ttl=timedelta(minutes=settings.auth_lock_minutes),
    )


def get_journal(login_logs: LoginInfoServiceDep) -> LoginJournal:
    return LoginJournal(login_logs)


JournalDep = Annotated[LoginJournal, Depends(get_journal)]


def get_email_login(
    users: UserServiceDep,
    codes: EmailCodeServiceDep,
    lockout: Annotated[LoginLockout, Depends(get_login_lockout)],
) -> EmailLogin:
    """邮箱登录这一路。发码接口直接要它，所以它有自己的入口，不只是注册表里的一项。"""
    return EmailLogin(users, codes, lockout)


EmailLoginDep = Annotated[EmailLogin, Depends(get_email_login)]


def get_sms_login(
    users: UserServiceDep,
    codes: SmsCodeServiceDep,
    lockout: Annotated[LoginLockout, Depends(get_login_lockout)],
) -> SmsLogin:
    """手机验证码登录这一路。发码接口直接要它，所以它有自己的入口，不只是注册表里的一项。"""
    return SmsLogin(users, codes, lockout)


SmsLoginDep = Annotated[SmsLogin, Depends(get_sms_login)]


def get_login_strategies(
    users: UserServiceDep,
    captcha: CaptchaServiceDep,
    lockout: Annotated[LoginLockout, Depends(get_login_lockout)],
    email: EmailLoginDep,
    sms: SmsLoginDep,
) -> Mapping[GrantType, LoginStrategy[Any]]:
    """哪种登录方式由谁来认人。加一种登录方式，这里加一行。

    这张表就是 RuoYi 那句 `SpringUtils.getBean(grantType + "AuthStrategy")` 的全部内容，
    只不过写出来了：谁在表里一目了然，不用去猜容器里注册了什么。

    邮箱那一项走 `EmailLoginDep` 而不是在这里 new 一个，这样发码接口和登录接口拿到的是
    同一个实例——它俩共用"哪些地址能收到码"这条规则，各建一个迟早会配出两套。
    """
    return {
        GrantType.PASSWORD: PasswordLogin(users, captcha, lockout),
        GrantType.EMAIL: email,
        GrantType.SMS: sms,
    }


def get_auth_service(
    users: UserServiceDep,
    tenants: TenantServiceDep,
    clients: ClientServiceDep,
    journal: JournalDep,
    tokens: Annotated[TokenRepository, Depends(get_token_repository)],
    strategies: Annotated[Mapping[GrantType, LoginStrategy[Any]], Depends(get_login_strategies)],
) -> AuthService:
    settings = get_settings()
    return AuthService(
        users,
        tenants,
        clients,
        journal,
        tokens,
        strategies,
        access_ttl=timedelta(minutes=settings.auth_access_token_expire_minutes),
        max_devices=settings.auth_max_devices,
        exclusive_device_type=settings.auth_exclusive_device_type,
        track_last_seen=settings.auth_track_last_seen,
    )


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_registration_service(
    users: UserServiceDep,
    tenants: TenantServiceDep,
    captcha: CaptchaServiceDep,
    journal: JournalDep,
) -> RegistrationService:
    return RegistrationService(
        users,
        tenants,
        captcha,
        journal,
        register_enabled=get_settings().register_enabled,
    )


RegistrationServiceDep = Annotated[RegistrationService, Depends(get_registration_service)]


def get_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """取出 Authorization: Bearer 里的令牌串。没带头、或者 scheme 不是 Bearer 都拿到 None。"""
    if credentials is None:
        raise NotAuthenticated("请求没有携带 Authorization 头")
    return credentials.credentials


BearerTokenDep = Annotated[str, Depends(get_bearer_token)]


async def get_current_session(
    request: Request, token: BearerTokenDep, service: AuthServiceDep
) -> AuthSession:
    """当前请求是谁。需要登录的接口声明 `CurrentUserDep` 就有了。

    顺手把会话挂到 `request.state.user`，操作日志的"操作人"和"租户"从那里取
    （`core/operlog/route.py` 的 `oper_name` / `oper_tenant_id`）。挂在这里而不是写个
    中间件：中间件要为每个请求解一遍令牌，等于把认证做两遍，而且匿名接口白解。
    """
    session = await service.resolve(token)
    request.state.user = session
    return session


CurrentUserDep = Annotated[AuthSession, Depends(get_current_session)]


async def get_super_admin(session: CurrentUserDep, users: UserServiceDep) -> AuthSession:
    """当前请求必须是超级管理员发出的，否则 403。

    **这是角色模块落地前的过渡措施**，管别人会话的那几个接口先靠它挡着。判定本身在 user
    模块（`ensure_super_admin`），只认 `id == 1`，表达不了"运维角色也能强退"。角色模块接上
    之后，把这一个依赖换成权限校验就够了，端点一行不用动。

    每次调用多一次主键点查。挂它的都是低频的管理接口，不进普通请求的路径。
    """
    await users.ensure_super_admin(session.user_id)
    return session


SuperAdminDep = Annotated[AuthSession, Depends(get_super_admin)]

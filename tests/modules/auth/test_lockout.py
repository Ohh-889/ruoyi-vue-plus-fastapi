"""连错锁定：什么算一次"输错"，什么不算。

跑的是整条登录路径而不是 `LoginLockout` 自己，因为这块唯一容易错的地方是 `guard()` 圈住了
哪几步——单独测计数器不会发现"账号停用被算成一次输错密码"。

计数器是真的（fakeredis），用户模块是替身。
"""

from __future__ import annotations

import pytest

from app.modules.auth.exceptions import AccountLocked
from app.modules.auth.journal import failure_message
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from app.modules.captcha.exceptions import CaptchaMismatch
from app.modules.user.exceptions import BadCredentials, EmailNotRegistered, UserDisabled

from .conftest import (
    MAX_LOGIN_ATTEMPTS,
    FakeCaptchaService,
    FakeTenantService,
    FakeUserService,
    make_service,
)
from .test_login import a_login, an_email_login


async def test_a_wrong_password_counts_until_the_account_is_locked(
    service: AuthService, users: FakeUserService
) -> None:
    users.credentials_error = BadCredentials("alice")

    for _ in range(MAX_LOGIN_ATTEMPTS - 1):
        with pytest.raises(BadCredentials):
            await service.login(a_login())

    with pytest.raises(AccountLocked):
        await service.login(a_login())


async def test_a_failure_says_how_many_tries_are_left(
    service: AuthService, users: FakeUserService
) -> None:
    users.credentials_error = BadCredentials("alice")

    with pytest.raises(BadCredentials) as raised:
        await service.login(a_login())

    assert failure_message(raised.value).endswith(f"还可以再试 {MAX_LOGIN_ATTEMPTS - 1} 次")


async def test_logging_in_clears_the_counter(service: AuthService, users: FakeUserService) -> None:
    """不清的话，一个每天都会输错一两次的人迟早会被自己锁住。"""
    users.credentials_error = BadCredentials("alice")
    for _ in range(MAX_LOGIN_ATTEMPTS - 1):
        with pytest.raises(BadCredentials):
            await service.login(a_login())
    users.credentials_error = None

    await service.login(a_login())

    users.credentials_error = BadCredentials("alice")
    with pytest.raises(BadCredentials):
        await service.login(a_login())


async def test_a_disabled_account_is_not_counted_as_a_wrong_password(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """密码是对的，这个人只是被停用了。

    算进去的话他每登录一次就往锁定上走一格，第 5 次拿到的是"登录失败次数过多"——而他等
    十分钟再来还是登不上；中间几次的文案还会变成"账号已停用，还可以再试 4 次"，这句同样
    会原样写进 sys_logininfor。
    """
    users.get_active_error = UserDisabled("alice")
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens)

    for _ in range(MAX_LOGIN_ATTEMPTS + 1):
        with pytest.raises(UserDisabled) as raised:
            await service.login(a_login())

    assert "还可以再试" not in failure_message(raised.value)


async def test_a_wrong_captcha_is_not_counted(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """不知道密码的人也能填错验证码，算进去等于给了任何人一个锁死别人账号的开关。"""
    captcha = FakeCaptchaService(enabled=True, error=CaptchaMismatch("u-1"))
    service = make_service(users, tenants, captcha, tokens)

    for _ in range(MAX_LOGIN_ATTEMPTS + 1):
        with pytest.raises(CaptchaMismatch):
            await service.login(a_login(captcha_id="u-1", captcha_answer="nope"))

    captcha.error = None
    assert (await service.login(a_login(captcha_id="u-1", captcha_answer="ok"))).access_token


async def test_an_unregistered_email_is_not_counted(
    tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """邮箱登录圈的是验码那一步：查不到账号说明这个邮箱没注册，那不是"输错了"。"""
    users = FakeUserService(by_email_error=EmailNotRegistered("stranger@example.com"))
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens)

    for _ in range(MAX_LOGIN_ATTEMPTS + 1):
        with pytest.raises(EmailNotRegistered):
            await service.login(an_email_login())

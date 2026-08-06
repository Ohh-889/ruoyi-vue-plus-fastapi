"""连错锁定：什么算一次"输错"，什么不算。

"什么算一次输错"跑的是整条登录路径而不是 `LoginLockout` 自己，因为这块唯一容易错的地方是
`guard()` 圈住了哪几步——单独测计数器不会发现"账号停用被算成一次输错密码"。文件末尾那几条
测的是计数器怎么落地（有没有过期时间、窗口怎么滑），走 `guard()` 就够。

计数器是真的（fakeredis），用户模块是替身。
"""

from __future__ import annotations

import pytest

from app.modules.auth.constants import LOCKOUT_KEY_NAMESPACE
from app.modules.auth.exceptions import AccountLocked
from app.modules.auth.journal import failure_message
from app.modules.auth.lockout import LoginLockout
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from app.modules.captcha.exceptions import CaptchaMismatch
from app.modules.user.exceptions import BadCredentials, EmailNotRegistered, UserDisabled
from tests.infra.redis.conftest import FakePrefixedRedis

from .conftest import (
    MAX_LOGIN_ATTEMPTS,
    FakeCaptchaService,
    FakeTenantService,
    FakeUserService,
    make_service,
)
from .test_login import a_login, an_email_login

A_TENANT = "000000"
AN_IDENTITY = "alice"
COUNTER_KEY = f"{LOCKOUT_KEY_NAMESPACE}:{A_TENANT}:{AN_IDENTITY}"


async def fail_once(lockout: LoginLockout) -> None:
    """直接过一次 guard，不绕整条登录路径——这几条测的是计数器本身怎么落地。"""
    with pytest.raises(BadCredentials):
        async with lockout.guard(A_TENANT, AN_IDENTITY):
            raise BadCredentials(AN_IDENTITY)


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


async def test_the_counter_expires_on_its_own(
    lockout: LoginLockout, redis: FakePrefixedRedis
) -> None:
    """锁定必须能自己解除，不需要人来清 key。"""
    await fail_once(lockout)

    assert await redis.ttl(COUNTER_KEY) > 0


async def test_a_failure_never_leaves_a_counter_without_an_expiry(
    lockout: LoginLockout, redis: FakePrefixedRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """回归：计数和续期是一条命令，不是 INCR 完再补一条 EXPIRE。

    分两条发的话，进程在两条之间挂掉、或者 EXPIRE 那次抖动失败，就留下一个没有 TTL 的
    计数器——那个账号会被永久锁死，只能人工进 redis 删 key。这里用"让 EXPIRE 发不出去"
    代替进程崩溃。
    """

    async def refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("EXPIRE 没发出去")

    monkeypatch.setattr(redis, "expire", refuse)

    await fail_once(lockout)

    assert await redis.ttl(COUNTER_KEY) > 0


async def test_a_new_failure_pushes_the_lockout_window_back(
    lockout: LoginLockout, redis: FakePrefixedRedis
) -> None:
    """锁定从"最后一次输错"起算。从第一次起算的话，攻击者卡着窗口边缘就能一直试下去。"""
    await fail_once(lockout)
    await redis.pexpire(COUNTER_KEY, 5_000)

    await fail_once(lockout)

    assert await redis.pttl(COUNTER_KEY) > 5_000


async def test_unlocking_lets_a_locked_account_try_again(
    lockout: LoginLockout, redis: FakePrefixedRedis
) -> None:
    """管理员手工解锁，对应 RuoYi 的 `/monitor/logininfor/unlock/{userName}`。"""
    for _ in range(MAX_LOGIN_ATTEMPTS):
        with pytest.raises((BadCredentials, AccountLocked)):
            async with lockout.guard(A_TENANT, AN_IDENTITY):
                raise BadCredentials(AN_IDENTITY)

    unlocked = await lockout.unlock(A_TENANT, AN_IDENTITY)

    assert unlocked is True
    assert await redis.get(COUNTER_KEY) is None
    async with lockout.guard(A_TENANT, AN_IDENTITY):
        pass


async def test_unlocking_an_account_that_was_never_locked_still_succeeds(
    lockout: LoginLockout,
) -> None:
    """要的是"这个人现在能登录"，不是"我刚才确实解开了一把锁"。"""
    assert await lockout.unlock(A_TENANT, AN_IDENTITY) is False


async def test_unlocking_only_touches_the_identity_it_was_asked_for(
    lockout: LoginLockout, redis: FakePrefixedRedis
) -> None:
    """key 里带着租户和身份，解一个不该把别人的计数一起清掉。"""
    await fail_once(lockout)

    await lockout.unlock("000001", AN_IDENTITY)

    assert await redis.get(COUNTER_KEY) == "1"

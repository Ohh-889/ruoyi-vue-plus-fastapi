"""注册用例的测试，全部用替身，不连库也不连 redis。

这一层验的是编排：先看开关、再验验证码、最后才查库。各模块自己的规则在各自的测试里。
"""

from __future__ import annotations

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.tenant import DEFAULT_TENANT_ID
from app.modules.auth.exceptions import RegistrationDisabled
from app.modules.auth.journal import Caller
from app.modules.auth.registration import Registration, RegistrationService
from app.modules.captcha.exceptions import CaptchaMismatch
from app.modules.config.constants import REGISTER_USER_KEY
from app.modules.logininfor.constants import LoginStatus
from app.modules.tenant.exceptions import TenantAccountLimitReached
from app.modules.user.exceptions import UsernameTaken
from tests.modules.config.conftest import FakeConfigService

from .conftest import (
    FakeCaptchaService,
    FakeLoginInfoService,
    FakeTenantService,
    FakeUserService,
    make_registration_service,
)


def a_request(**overrides: str) -> Registration:
    """用例收的是 Registration，不是请求体。请求体怎么翻过来见 register_request.py。"""
    fields: dict[str, str] = {
        "tenant_id": DEFAULT_TENANT_ID,
        "username": "alice",
        "password": "s3cret",
    }
    return Registration(**(fields | overrides))


async def test_registering_returns_the_new_account(
    registration: RegistrationService, users: FakeUserService
) -> None:
    response = await registration.register(a_request())

    assert response.user_id == users.new_user_id
    assert response.username == "alice"


async def test_the_plain_password_reaches_the_user_module(
    registration: RegistrationService, users: FakeUserService
) -> None:
    """哈希是 user 模块的事，auth 原样传过去，不在这里先算一遍。"""
    await registration.register(a_request())

    assert users.created == [{"tenant_id": "000000", "username": "alice", "password": "s3cret"}]


async def test_the_tenant_defaults_to_the_default_one(
    registration: RegistrationService, users: FakeUserService, tenants: FakeTenantService
) -> None:
    await registration.register(a_request())

    assert tenants.calls == [("000000", 0)]
    assert users.created[0]["tenant_id"] == "000000"


async def test_the_requested_tenant_is_used_everywhere(
    registration: RegistrationService, users: FakeUserService, tenants: FakeTenantService
) -> None:
    await registration.register(a_request(tenant_id="000001"))

    assert users.counted == ["000001"]
    assert tenants.calls == [("000001", 0)]
    assert users.created[0]["tenant_id"] == "000001"


async def test_the_tenant_check_gets_the_current_head_count(
    tenants: FakeTenantService, captcha: FakeCaptchaService
) -> None:
    """人数上限归租户模块判，用户数归用户模块数，两边靠这个参数接上。"""
    users = FakeUserService(user_count=7)
    registration = make_registration_service(users, tenants, captcha, register_enabled=True)

    await registration.register(a_request())

    assert tenants.calls == [("000000", 7)]


# --- 注册开关 ---------------------------------------------------------------


async def test_a_closed_registration_is_refused(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
) -> None:
    registration = make_registration_service(users, tenants, captcha, register_enabled=False)

    with pytest.raises(RegistrationDisabled):
        await registration.register(a_request())


async def test_a_closed_registration_touches_nothing(
    users: FakeUserService, tenants: FakeTenantService, login_logs: FakeLoginInfoService
) -> None:
    """关着注册的部署不该为匿名请求跑 SQL，也不该消耗验证码。"""
    captcha = FakeCaptchaService(enabled=True)
    registration = make_registration_service(
        users, tenants, captcha, login_logs=login_logs, register_enabled=False
    )

    with pytest.raises(RegistrationDisabled):
        await registration.register(a_request(captcha_answer="AB12", captcha_id="u-1"))

    assert captcha.calls == []
    assert users.counted == []
    assert tenants.calls == []
    assert users.created == []
    assert login_logs.recorded == []


async def test_the_switch_comes_from_the_config_table_not_the_environment(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
) -> None:
    """部署时 REGISTER_ENABLED 关着，租户在管理页上把它打开，不重启就该生效。"""
    registration = make_registration_service(
        users,
        tenants,
        captcha,
        configs=FakeConfigService({REGISTER_USER_KEY: "true"}),
        register_enabled_default=False,
    )

    response = await registration.register(a_request())

    assert response.username == "alice"


@pytest.mark.parametrize("fallback", [True, False])
async def test_a_key_missing_from_the_table_falls_back_to_the_environment(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
    fallback: bool,
) -> None:
    """接管一个已有的库、或者 alembic stamp head 跳过了初始数据时走的就是这条。"""
    registration = make_registration_service(
        users,
        tenants,
        captcha,
        configs=FakeConfigService(),
        register_enabled_default=fallback,
    )

    if fallback:
        assert (await registration.register(a_request())).username == "alice"
    else:
        with pytest.raises(RegistrationDisabled):
            await registration.register(a_request())


async def test_the_switch_is_read_inside_the_tenant_that_is_registering(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
) -> None:
    """注册发生在拿到身份之前，租户上下文由用例自己圈。

    圈漏了的话读的是随便哪家的开关：A 租户关着注册，照样能从 B 租户那一行拿到"开"。
    """
    configs = FakeConfigService({REGISTER_USER_KEY: "true"})
    registration = make_registration_service(users, tenants, captcha, configs=configs)

    await registration.register(a_request(tenant_id="000042"))

    assert configs.read_tenants == ["000042"]


# --- 验证码 -----------------------------------------------------------------


async def test_the_captcha_is_checked_when_it_is_on(
    users: FakeUserService, tenants: FakeTenantService
) -> None:
    captcha = FakeCaptchaService(enabled=True)
    registration = make_registration_service(users, tenants, captcha, register_enabled=True)

    await registration.register(a_request(captcha_answer="AB12", captcha_id="u-1"))

    assert captcha.calls == [("u-1", "AB12")]


async def test_a_disabled_captcha_is_not_checked(
    registration: RegistrationService, captcha: FakeCaptchaService, users: FakeUserService
) -> None:
    await registration.register(a_request())

    assert captcha.calls == []
    assert len(users.created) == 1


async def test_a_wrong_captcha_stops_the_registration(
    users: FakeUserService, tenants: FakeTenantService
) -> None:
    captcha = FakeCaptchaService(enabled=True, error=CaptchaMismatch("u-1"))
    registration = make_registration_service(users, tenants, captcha, register_enabled=True)

    with pytest.raises(CaptchaMismatch):
        await registration.register(a_request(captcha_answer="nope", captcha_id="u-1"))

    assert users.created == []
    assert tenants.calls == []


async def test_a_missing_captcha_answer_does_not_slip_through(
    users: FakeUserService, tenants: FakeTenantService
) -> None:
    """开着验证码却不传，也得走一遍校验（拿空串去查，结果是查不到答案）。"""
    captcha = FakeCaptchaService(enabled=True)
    registration = make_registration_service(users, tenants, captcha, register_enabled=True)

    await registration.register(a_request())

    assert captcha.calls == [("", "")]


# --- 上游模块拒绝时不落库 -----------------------------------------------------


async def test_a_full_tenant_stops_the_registration(users: FakeUserService) -> None:
    tenants = FakeTenantService(error=TenantAccountLimitReached("000000", 2))
    captcha = FakeCaptchaService(enabled=False)
    registration = make_registration_service(users, tenants, captcha, register_enabled=True)

    with pytest.raises(TenantAccountLimitReached):
        await registration.register(a_request())

    assert users.created == []


async def test_a_taken_account_name_comes_back_as_is(
    tenants: FakeTenantService, captcha: FakeCaptchaService, login_logs: FakeLoginInfoService
) -> None:
    """user 模块的异常原样上抛，auth 不翻译成自己的异常，那只会多一层映射要维护。

    这一种不进登录日志，和 RuoYi 一样：它的 recordLogininfor 在 register 最后一行，
    账号名被占那句 throw 走不到。
    """

    class RefusingUserService(FakeUserService):
        async def register(self, *, tenant_id: str, username: str, password: str) -> int:
            raise UsernameTaken(username)

    registration = make_registration_service(
        RefusingUserService(), tenants, captcha, login_logs=login_logs, register_enabled=True
    )

    with pytest.raises(UsernameTaken):
        await registration.register(a_request())

    assert login_logs.recorded == []


# --- 登录日志 ---------------------------------------------------------------


async def test_a_successful_registration_lands_in_the_login_journal(
    registration: RegistrationService, login_logs: FakeLoginInfoService
) -> None:
    await registration.register(a_request(), caller=Caller(ip="203.0.113.7", user_agent="curl"))

    assert len(login_logs.recorded) == 1
    recorded = login_logs.recorded[0]
    assert recorded.tenant_id == "000000"
    assert recorded.username == "alice"
    assert recorded.status is LoginStatus.SUCCESS
    assert recorded.message == "注册成功"
    assert recorded.ip == "203.0.113.7"


async def test_a_wrong_captcha_lands_in_the_login_journal(
    users: FakeUserService, tenants: FakeTenantService, login_logs: FakeLoginInfoService
) -> None:
    """记的是发给用户的那一句，管理员在登录日志里看到的和用户当时看到的对得上。"""
    captcha = FakeCaptchaService(enabled=True, error=CaptchaMismatch("u-1"))
    registration = make_registration_service(
        users, tenants, captcha, login_logs=login_logs, register_enabled=True
    )

    with pytest.raises(CaptchaMismatch):
        await registration.register(
            a_request(captcha_answer="nope", captcha_id="u-1"), caller=Caller(ip="203.0.113.7")
        )

    assert len(login_logs.recorded) == 1
    recorded = login_logs.recorded[0]
    assert recorded.username == "alice"
    assert recorded.status is LoginStatus.FAIL
    assert recorded.message == "验证码错误，请重新获取"
    assert recorded.ip == "203.0.113.7"


async def test_a_broken_captcha_store_is_not_journalled(
    users: FakeUserService, tenants: FakeTenantService, login_logs: FakeLoginInfoService
) -> None:
    """redis 挂着时 verify 抛的是连接错误，那不是"有人来试验证码"，不进这张表。"""
    captcha = FakeCaptchaService(enabled=True, error=RedisConnectionError("redis down"))
    registration = make_registration_service(
        users, tenants, captcha, login_logs=login_logs, register_enabled=True
    )

    with pytest.raises(RedisConnectionError):
        await registration.register(a_request(captcha_answer="AB12", captcha_id="u-1"))

    assert login_logs.recorded == []


async def test_a_full_tenant_is_not_journalled(
    users: FakeUserService, captcha: FakeCaptchaService, login_logs: FakeLoginInfoService
) -> None:
    """配额满同样不记，RuoYi 那边连这一步都没有。"""
    tenants = FakeTenantService(error=TenantAccountLimitReached("000000", 2))
    registration = make_registration_service(
        users, tenants, captcha, login_logs=login_logs, register_enabled=True
    )

    with pytest.raises(TenantAccountLimitReached):
        await registration.register(a_request())

    assert login_logs.recorded == []

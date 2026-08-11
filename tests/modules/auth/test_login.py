"""登录、登出、续签的用例测试。

用户和租户是替身，令牌仓储是真的（跑在 fakeredis 上）：本模块自己的规则全长在令牌上，
把它换成内存字典等于把要测的东西测掉了。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fakeredis import FakeAsyncRedis

from app.core.pagination import PageWindow
from app.infra.ipregion import LOCAL_ADDRESS
from app.modules.auth.credentials import EmailCredentials, PasswordCredentials, SmsCredentials
from app.modules.auth.exceptions import (
    AccessTokenExpired,
    AccessTokenRotated,
    ClientIdMismatch,
    DeviceKicked,
    InvalidRefreshToken,
    NotAuthenticated,
    SessionIdle,
)
from app.modules.auth.journal import Caller
from app.modules.auth.online import DeviceFilter, OnlineService
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from app.modules.auth.session import OnlineDevice
from app.modules.auth.strategies import EmailLogin, SmsLogin
from app.modules.captcha.exceptions import CaptchaMismatch
from app.modules.client.exceptions import ClientDisabled, ClientNotFound, GrantTypeNotAllowed
from app.modules.emailcode.exceptions import EmailCodeExpired, EmailCodeMismatch
from app.modules.smscode.exceptions import SmsCodeExpired, SmsCodeMismatch
from app.modules.tenant.exceptions import TenantDisabled
from app.modules.user.exceptions import (
    BadCredentials,
    EmailNotRegistered,
    PhoneNotRegistered,
    UserDisabled,
)
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

from .conftest import (
    ALICE,
    ALICE_EMAIL,
    ALICE_PHONE,
    PC_CLIENT_ID,
    FakeCaptchaService,
    FakeClientService,
    FakeEmailCodeService,
    FakeSmsCodeService,
    FakeTenantService,
    FakeUserService,
    make_email_login,
    make_service,
    make_sms_login,
)

# 一个真实的 UA，用来验在线列表里的浏览器和操作系统确实解析出来了
CHROME_ON_MAC = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def a_login(**overrides: str) -> PasswordCredentials:
    """用例收的是凭据，不是请求体。请求体怎么翻成凭据由 test_strategies.py 盯着。"""
    fields: dict[str, str] = {
        "username": "alice",
        "password": "s3cret",
        "client_id": PC_CLIENT_ID,
        "tenant_id": ALICE.tenant_id,
    }
    return PasswordCredentials(**(fields | overrides))


def an_email_login(**overrides: str) -> EmailCredentials:
    fields: dict[str, str] = {
        "email": ALICE_EMAIL,
        "email_code": "123456",
        "client_id": PC_CLIENT_ID,
        "tenant_id": ALICE.tenant_id,
    }
    return EmailCredentials(**(fields | overrides))


def an_sms_login(**overrides: str) -> SmsCredentials:
    fields: dict[str, str] = {
        "phone": ALICE_PHONE,
        "sms_code": "123456",
        "client_id": PC_CLIENT_ID,
        "tenant_id": ALICE.tenant_id,
    }
    return SmsCredentials(**(fields | overrides))


# --- 登录 -------------------------------------------------------------------


async def test_logging_in_returns_two_different_tokens(service: AuthService) -> None:
    token = await service.login(a_login())

    assert token.access_token
    assert token.refresh_token
    assert token.access_token != token.refresh_token


async def test_the_issued_token_resolves_to_the_logged_in_user(service: AuthService) -> None:
    token = await service.login(a_login())

    session = await service.resolve(token.access_token)

    assert session.user_id == ALICE.id
    assert session.username == ALICE.username
    assert session.nickname == ALICE.nickname
    assert session.tenant_id == ALICE.tenant_id


async def test_every_login_issues_a_fresh_token(service: AuthService) -> None:
    """两次登录互不影响，同一个人可以在手机和电脑上同时登着。"""
    first = await service.login(a_login())
    second = await service.login(a_login())

    assert first.access_token != second.access_token
    assert (await service.resolve(first.access_token)).user_id == ALICE.id
    assert (await service.resolve(second.access_token)).user_id == ALICE.id


async def test_the_raw_token_is_not_what_lands_in_redis(
    service: AuthService, redis: FakePrefixedRedis
) -> None:
    """存的是摘要。redis 被 dump 出去时，看到的人不能拿着 key 直接登进来。"""
    token = await service.login(a_login())

    keys = await redis.keys("*")

    assert keys
    assert not any(token.access_token in key or token.refresh_token in key for key in keys)


async def test_the_credentials_reach_the_user_module_as_is(
    service: AuthService, users: FakeUserService
) -> None:
    await service.login(a_login())

    assert users.verified == [{"tenant_id": "000000", "username": "alice", "password": "s3cret"}]


async def test_the_requested_tenant_is_used_everywhere(
    service: AuthService, users: FakeUserService, tenants: FakeTenantService
) -> None:
    await service.login(a_login(tenant_id="000001"))

    assert tenants.checked == ["000001"]
    assert users.verified[0]["tenant_id"] == "000001"


async def test_the_client_ip_is_recorded(service: AuthService, users: FakeUserService) -> None:
    await service.login(a_login(), caller=Caller(ip="10.0.0.9"))

    assert users.logins == [(ALICE.id, "10.0.0.9")]


async def test_a_wrong_password_issues_nothing(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    users.credentials_error = BadCredentials("alice")
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens)

    with pytest.raises(BadCredentials):
        await service.login(a_login())

    assert users.logins == []


async def test_a_disabled_tenant_is_refused_before_the_password_is_checked(
    users: FakeUserService, tokens: TokenRepository
) -> None:
    """租户停掉之后，它名下的人该看到"租户已停用"，而不是一个个去试密码对不对。"""
    tenants = FakeTenantService(error=TenantDisabled("000000"))
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens)

    with pytest.raises(TenantDisabled):
        await service.login(a_login())

    assert users.verified == []


# --- 客户端和授权类型 ---------------------------------------------------------


async def test_the_client_and_grant_type_reach_the_client_module(
    service: AuthService, clients: FakeClientService
) -> None:
    await service.login(a_login())

    assert clients.calls == [(PC_CLIENT_ID, "password")]


async def test_an_unknown_client_is_refused_before_the_password_is_checked(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    clients = FakeClientService(error=ClientNotFound(PC_CLIENT_ID))
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, clients=clients
    )

    with pytest.raises(ClientNotFound):
        await service.login(a_login())

    assert users.verified == []


async def test_a_client_without_this_grant_type_is_refused(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    clients = FakeClientService(error=GrantTypeNotAllowed(PC_CLIENT_ID, "password"))
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, clients=clients
    )

    with pytest.raises(GrantTypeNotAllowed):
        await service.login(a_login())

    assert users.verified == []


async def test_a_disabled_client_is_refused(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    clients = FakeClientService(error=ClientDisabled(PC_CLIENT_ID))
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, clients=clients
    )

    with pytest.raises(ClientDisabled):
        await service.login(a_login())

    assert users.verified == []


async def test_the_client_is_checked_before_the_tenant(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """没登记的端不该拿登录接口去试哪些租户存在。"""
    clients = FakeClientService(error=ClientNotFound(PC_CLIENT_ID))
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, clients=clients
    )

    with pytest.raises(ClientNotFound):
        await service.login(a_login())

    assert tenants.checked == []


# --- 邮箱验证码登录 -----------------------------------------------------------


async def test_logging_in_by_email_issues_the_same_pair(service: AuthService) -> None:
    """两种方式发出来的东西必须完全一样，前端拿到的是同一个 LoginToken。"""
    token = await service.login(an_email_login())

    assert token.access_token
    assert token.refresh_token
    assert (await service.resolve(token.access_token)).user_id == ALICE.id


async def test_the_email_code_is_verified(
    service: AuthService, codes: FakeEmailCodeService
) -> None:
    await service.login(an_email_login(email_code="424242"))

    assert codes.verified == [(ALICE_EMAIL, "424242")]


async def test_the_account_is_looked_up_by_email(
    service: AuthService, users: FakeUserService
) -> None:
    await service.login(an_email_login(tenant_id="000001"))

    assert users.by_email == [("000001", ALICE_EMAIL)]
    assert users.verified == []


async def test_a_wrong_email_code_never_reaches_the_account_lookup(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """先验码再查账号：反过来的话，随便填个码就能试出这个邮箱注册没注册。"""
    codes = FakeEmailCodeService(verify_error=EmailCodeMismatch(ALICE_EMAIL))
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens, codes=codes)

    with pytest.raises(EmailCodeMismatch):
        await service.login(an_email_login())

    assert users.by_email == []


async def test_an_expired_email_code_issues_nothing(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    codes = FakeEmailCodeService(verify_error=EmailCodeExpired(ALICE_EMAIL))
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens, codes=codes)

    with pytest.raises(EmailCodeExpired):
        await service.login(an_email_login())

    assert users.logins == []


async def test_an_email_with_no_account_is_refused(
    tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    users = FakeUserService(by_email_error=EmailNotRegistered(ALICE_EMAIL))
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens)

    with pytest.raises(EmailNotRegistered):
        await service.login(an_email_login())

    assert users.logins == []


async def test_email_login_does_not_touch_the_image_captcha(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """图形验证码是密码登录那条路上的东西，邮件本身就是一次所有权验证。"""
    captcha = FakeCaptchaService(enabled=True)
    service = make_service(users, tenants, captcha, tokens)

    await service.login(an_email_login())

    assert captcha.calls == []


async def test_email_login_still_checks_the_client_and_the_tenant(
    users: FakeUserService, tokens: TokenRepository
) -> None:
    """这两道在所有登录方式之前，不归任何一种方式自己管。"""
    tenants = FakeTenantService(error=TenantDisabled("000000"))
    clients = FakeClientService()
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, clients=clients
    )

    with pytest.raises(TenantDisabled):
        await service.login(an_email_login())

    assert clients.calls == [(PC_CLIENT_ID, "email")]
    assert users.by_email == []


# --- 发邮箱验证码 -------------------------------------------------------------


async def test_sending_a_code_goes_to_the_requested_address(
    email_login: EmailLogin, codes: FakeEmailCodeService
) -> None:
    await email_login.send_code(ALICE_EMAIL, tenant_id=ALICE.tenant_id)

    assert codes.sent == [ALICE_EMAIL]


async def test_an_unregistered_address_gets_no_mail_and_no_error() -> None:
    """不发，也不报错：报错等于开放一个不要凭据就能枚举用户邮箱的接口。

    不发是为了保住自己的 SMTP —— 否则任何人都能拿这个接口往任意地址发信。
    """
    codes = FakeEmailCodeService()
    email_login = make_email_login(FakeUserService(has_email=False), codes)

    await email_login.send_code("stranger@example.com", tenant_id=ALICE.tenant_id)

    assert codes.sent == []


async def test_skipping_an_unregistered_address_says_so_in_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """对调用方沉默，对运维不能沉默：否则"点了发送没收到"查不出是哪一步没走。"""
    email_login = make_email_login(FakeUserService(has_email=False), FakeEmailCodeService())

    with caplog.at_level(logging.INFO, logger="app.modules.auth.strategies.email"):
        await email_login.send_code("stranger@example.com", tenant_id=ALICE.tenant_id)

    assert "stranger@example.com" in caplog.text


async def test_the_address_is_looked_up_in_the_requested_tenant(
    email_login: EmailLogin, users: FakeUserService
) -> None:
    await email_login.send_code(ALICE_EMAIL, tenant_id="000001")

    assert users.existence_checks == [("000001", ALICE_EMAIL)]


# --- 手机验证码登录 -----------------------------------------------------------


async def test_logging_in_by_sms_issues_the_same_pair(service: AuthService) -> None:
    """三种方式发出来的东西必须完全一样，前端拿到的是同一个 LoginToken。"""
    token = await service.login(an_sms_login())

    assert token.access_token
    assert token.refresh_token
    assert (await service.resolve(token.access_token)).user_id == ALICE.id


async def test_the_sms_code_is_verified(
    service: AuthService, sms_codes: FakeSmsCodeService
) -> None:
    await service.login(an_sms_login(sms_code="424242"))

    assert sms_codes.verified == [(ALICE_PHONE, "424242")]


async def test_the_account_is_looked_up_by_phone(
    service: AuthService, users: FakeUserService
) -> None:
    await service.login(an_sms_login(tenant_id="000001"))

    assert users.by_phone == [("000001", ALICE_PHONE)]
    assert users.verified == []


async def test_a_wrong_sms_code_never_reaches_the_account_lookup(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """先验码再查账号：反过来的话，随便填个码就能试出这个号码注册没注册。"""
    sms_codes = FakeSmsCodeService(verify_error=SmsCodeMismatch(ALICE_PHONE))
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, sms_codes=sms_codes
    )

    with pytest.raises(SmsCodeMismatch):
        await service.login(an_sms_login())

    assert users.by_phone == []


async def test_an_expired_sms_code_issues_nothing(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    sms_codes = FakeSmsCodeService(verify_error=SmsCodeExpired(ALICE_PHONE))
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, sms_codes=sms_codes
    )

    with pytest.raises(SmsCodeExpired):
        await service.login(an_sms_login())

    assert users.logins == []


async def test_a_phone_with_no_account_is_refused(
    tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    users = FakeUserService(by_phone_error=PhoneNotRegistered(ALICE_PHONE))
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens)

    with pytest.raises(PhoneNotRegistered):
        await service.login(an_sms_login())

    assert users.logins == []


async def test_sms_login_does_not_touch_the_image_captcha(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """图形验证码是密码登录那条路上的东西，收得到短信本身就是一次所有权验证。"""
    captcha = FakeCaptchaService(enabled=True)
    service = make_service(users, tenants, captcha, tokens)

    await service.login(an_sms_login())

    assert captcha.calls == []


async def test_sms_login_still_checks_the_client_and_the_tenant(
    users: FakeUserService, tokens: TokenRepository
) -> None:
    """这两道在所有登录方式之前，不归任何一种方式自己管。"""
    tenants = FakeTenantService(error=TenantDisabled("000000"))
    clients = FakeClientService()
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, clients=clients
    )

    with pytest.raises(TenantDisabled):
        await service.login(an_sms_login())

    assert clients.calls == [(PC_CLIENT_ID, "sms")]
    assert users.by_phone == []


# --- 发手机验证码 -------------------------------------------------------------


async def test_sending_a_sms_code_goes_to_the_requested_number(
    sms_login: SmsLogin, sms_codes: FakeSmsCodeService
) -> None:
    await sms_login.send_code(ALICE_PHONE, tenant_id=ALICE.tenant_id)

    assert sms_codes.sent == [ALICE_PHONE]


async def test_an_unregistered_number_gets_no_text_and_no_error() -> None:
    """不发，也不报错：报错等于开放一个不要凭据就能枚举用户手机号的接口。

    不发是因为短信按条计费——否则任何人都能拿这个接口花我们的钱往任意号码发。
    """
    sms_codes = FakeSmsCodeService()
    sms_login = make_sms_login(FakeUserService(has_phone=False), sms_codes)

    await sms_login.send_code("13900139000", tenant_id=ALICE.tenant_id)

    assert sms_codes.sent == []


async def test_skipping_an_unregistered_number_says_so_in_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """同邮箱那条：对调用方沉默，对运维不能沉默。"""
    sms_login = make_sms_login(FakeUserService(has_phone=False), FakeSmsCodeService())

    with caplog.at_level(logging.INFO, logger="app.modules.auth.strategies.sms"):
        await sms_login.send_code("13900139000", tenant_id=ALICE.tenant_id)

    assert "13900139000" in caplog.text


async def test_the_number_is_looked_up_in_the_requested_tenant(
    sms_login: SmsLogin, users: FakeUserService
) -> None:
    await sms_login.send_code(ALICE_PHONE, tenant_id="000001")

    assert users.phone_checks == [("000001", ALICE_PHONE)]


# --- 登录时的验证码 -----------------------------------------------------------


async def test_the_captcha_is_checked_before_the_account(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """验证码在查账号之前：它便宜，又正是用来挡批量试密码的。

    客户端和租户那两道现在排在它前面 —— 图形验证码归密码登录这一种方式管，那两道对所有
    方式都一样。代价是一次填错验证码的请求多两次主键点查，真正的防撞库要靠限流。
    """
    captcha = FakeCaptchaService(enabled=True, error=CaptchaMismatch("u-1"))
    service = make_service(users, tenants, captcha, tokens)

    with pytest.raises(CaptchaMismatch):
        await service.login(a_login(captcha_answer="nope", captcha_id="u-1"))

    assert users.verified == []


async def test_a_disabled_captcha_is_not_checked(
    service: AuthService, captcha: FakeCaptchaService
) -> None:
    await service.login(a_login())

    assert captcha.calls == []


async def test_a_missing_captcha_answer_does_not_slip_through(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """开着验证码却不传，也得走一遍校验（拿空串去查，结果是查不到答案）。"""
    captcha = FakeCaptchaService(enabled=True)
    service = make_service(users, tenants, captcha, tokens)

    await service.login(a_login())

    assert captcha.calls == [("", "")]


# --- 校验访问令牌 -------------------------------------------------------------


async def test_an_unknown_token_is_refused(service: AuthService) -> None:
    with pytest.raises(NotAuthenticated):
        await service.resolve("nope")


async def test_an_expired_token_is_told_apart_from_an_unknown_one(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """两者必须是不同的异常：前端一个去续签、一个跳登录页，一个 401 分不出来。"""
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, access_ttl=timedelta(seconds=-1)
    )
    token = await service.login(a_login())

    with pytest.raises(AccessTokenExpired):
        await service.resolve(token.access_token)


async def test_a_rotated_token_is_told_apart_from_a_logged_out_one(service: AuthService) -> None:
    """两者在 redis 里都是"查不到"，但对长连接意义相反：被换掉了重连，被登出了停下。"""
    token = await service.login(a_login())

    await service.refresh(token.refresh_token)

    with pytest.raises(AccessTokenRotated):
        await service.resolve(token.access_token)


async def test_logging_out_does_not_look_like_a_rotation(service: AuthService) -> None:
    token = await service.login(a_login())

    await service.logout(token.access_token)

    with pytest.raises(NotAuthenticated) as raised:
        await service.resolve(token.access_token)
    assert not isinstance(raised.value, AccessTokenRotated)


# --- 长连接握手 ---------------------------------------------------------------


async def test_a_connection_from_the_client_that_got_the_token_is_accepted(
    service: AuthService,
) -> None:
    token = await service.login(a_login())

    session = await service.resolve_for_connection(
        token.access_token, client_id=PC_CLIENT_ID, require_client_id=True
    )

    assert session.user_id == ALICE.id


async def test_a_connection_from_another_client_is_refused(service: AuthService) -> None:
    token = await service.login(a_login())

    with pytest.raises(ClientIdMismatch):
        await service.resolve_for_connection(
            token.access_token, client_id="another-client", require_client_id=True
        )


async def test_a_connection_without_a_client_id_is_refused_when_it_is_required(
    service: AuthService,
) -> None:
    """漏传和传错一样拒绝，否则不传就能绕过整条规则。"""
    token = await service.login(a_login())

    with pytest.raises(ClientIdMismatch):
        await service.resolve_for_connection(
            token.access_token, client_id=None, require_client_id=True
        )


async def test_the_client_id_is_not_checked_when_it_is_not_required(service: AuthService) -> None:
    token = await service.login(a_login())

    session = await service.resolve_for_connection(
        token.access_token, client_id="another-client", require_client_id=False
    )

    assert session.user_id == ALICE.id


async def test_a_connection_with_an_unknown_token_is_refused_before_the_client_id(
    service: AuthService,
) -> None:
    """令牌先验：拿一张假令牌配上对的 clientId，不该换来"端不对"这种更具体的回答。"""
    with pytest.raises(NotAuthenticated):
        await service.resolve_for_connection("nope", client_id=PC_CLIENT_ID, require_client_id=True)


# --- 登出 -------------------------------------------------------------------


async def test_logging_out_kills_the_token(service: AuthService) -> None:
    token = await service.login(a_login())

    await service.logout(token.access_token)

    with pytest.raises(NotAuthenticated):
        await service.resolve(token.access_token)


async def test_logging_out_kills_the_refresh_token_too(service: AuthService) -> None:
    """只删访问令牌的话，人已经登出了，手里的刷新令牌还能把自己换回来。"""
    token = await service.login(a_login())

    await service.logout(token.access_token)

    with pytest.raises(InvalidRefreshToken):
        await service.refresh(token.refresh_token)


async def test_logging_out_twice_is_not_an_error(service: AuthService) -> None:
    """点登出 → 超时 → 再点一次，第二次不该弹红框，那次登出其实是成功的。"""
    token = await service.login(a_login())

    await service.logout(token.access_token)
    await service.logout(token.access_token)


async def test_logging_out_one_session_leaves_the_other_alone(service: AuthService) -> None:
    phone = await service.login(a_login())
    laptop = await service.login(a_login())

    await service.logout(phone.access_token)

    assert (await service.resolve(laptop.access_token)).user_id == ALICE.id


# --- 续签 -------------------------------------------------------------------


async def test_refreshing_issues_a_working_pair(service: AuthService) -> None:
    token = await service.login(a_login())

    renewed = await service.refresh(token.refresh_token)

    assert renewed.access_token != token.access_token
    assert (await service.resolve(renewed.access_token)).user_id == ALICE.id


async def test_a_refresh_token_only_works_once(service: AuthService) -> None:
    """被偷走的那张，只要真正的用户先用掉，攻击者手上那张就废了。"""
    token = await service.login(a_login())

    await service.refresh(token.refresh_token)

    with pytest.raises(InvalidRefreshToken):
        await service.refresh(token.refresh_token)


async def test_refreshing_kills_the_old_access_token(service: AuthService) -> None:
    """换发之后旧令牌还能用的话，泄漏出去的那张就是永久有效的。"""
    token = await service.login(a_login())

    await service.refresh(token.refresh_token)

    with pytest.raises(NotAuthenticated):
        await service.resolve(token.access_token)


async def test_an_unknown_refresh_token_is_refused(service: AuthService) -> None:
    with pytest.raises(InvalidRefreshToken):
        await service.refresh("nope")


async def test_refreshing_rechecks_the_account(
    service: AuthService, users: FakeUserService
) -> None:
    """停用是靠这一步生效的：会话躺在 redis 里不会自己失效，续签时重新查库才拦得住。"""
    token = await service.login(a_login())
    users.get_active_error = UserDisabled("alice")

    with pytest.raises(UserDisabled):
        await service.refresh(token.refresh_token)


async def test_a_failed_refresh_does_not_leave_the_old_token_usable(
    service: AuthService, users: FakeUserService
) -> None:
    """账号被停用时，旧令牌也必须一起作废，否则封号后还能再用一个有效期。"""
    token = await service.login(a_login())
    users.get_active_error = UserDisabled("alice")

    with pytest.raises(UserDisabled):
        await service.refresh(token.refresh_token)

    with pytest.raises(NotAuthenticated):
        await service.resolve(token.access_token)


async def test_a_failed_refresh_takes_the_device_off_the_list(
    service: AuthService, online: OnlineService, users: FakeUserService
) -> None:
    """两张令牌都作废了，设备记录留着的话，在线列表里就多出一台点不动的僵尸设备，
    而且要挂到刷新令牌到期才消失。"""
    token = await service.login(a_login())
    me = await service.resolve(token.access_token)
    users.get_active_error = UserDisabled("alice")

    with pytest.raises(UserDisabled):
        await service.refresh(token.refresh_token)

    assert await online.list_devices(me) == []
    assert (
        await online.list_tenant_devices(
            ALICE.tenant_id, DeviceFilter(), PageWindow(current=1, size=10)
        )
    ).total == 0


async def test_the_issued_pair_reports_its_own_lifetimes(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """报的有效期要和真正生效的那个是同一个值，不是各读一次配置。"""
    service = make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        tokens,
        access_ttl=timedelta(minutes=5),
    )

    token = await service.login(a_login())

    assert token.expires_in == 300
    assert token.refresh_expires_in == int(tokens.refresh_ttl.total_seconds())


async def test_refreshing_reports_the_lifetimes_too(service: AuthService) -> None:
    """续签和登录发出来的东西必须完全一样，包括这两个字段。"""
    token = await service.login(a_login())

    renewed = await service.refresh(token.refresh_token)

    assert renewed.expires_in == token.expires_in
    assert renewed.refresh_expires_in == token.refresh_expires_in


# --- 在线设备 ---------------------------------------------------------------


async def test_a_login_shows_up_in_the_device_list(
    service: AuthService, online: OnlineService
) -> None:
    token = await service.login(a_login(), caller=Caller(ip="10.0.0.1", user_agent=CHROME_ON_MAC))
    me = await service.resolve(token.access_token)

    devices = await online.list_devices(me)

    assert len(devices) == 1
    assert devices[0].sid == me.sid
    assert devices[0].device.ip == "10.0.0.1"
    assert devices[0].device.browser == "Chrome"
    assert devices[0].device.os == "Mac OS X"


async def test_two_logins_are_two_devices(service: AuthService, online: OnlineService) -> None:
    """多端登录：手机和电脑各算一台，互不覆盖。"""
    phone = await service.login(a_login())
    laptop = await service.login(a_login())
    me = await service.resolve(laptop.access_token)

    devices = await online.list_devices(me)

    assert len(devices) == 2
    # 最近登录的排在前面
    assert devices[0].sid == me.sid
    assert (await service.resolve(phone.access_token)).sid == devices[1].sid


async def test_kicking_a_device_kills_its_token_right_away(
    service: AuthService, online: OnlineService
) -> None:
    """秒踢：不用等访问令牌过期，下一个请求就已经不认了。"""
    phone = await service.login(a_login())
    laptop = await service.login(a_login())
    me = await service.resolve(laptop.access_token)
    phone_sid = (await service.resolve(phone.access_token)).sid

    await online.kick_device(me, phone_sid)

    with pytest.raises(NotAuthenticated):
        await service.resolve(phone.access_token)
    assert (await service.resolve(laptop.access_token)).user_id == ALICE.id


async def test_a_kicked_device_cannot_refresh_its_way_back(
    service: AuthService, online: OnlineService
) -> None:
    """被踢的那台手里还有一张没用过的刷新令牌。不拦住它，秒踢就被续签绕过去了。

    这里报的是"刷新令牌不存在"：踢人把那张一起删了，走不到设备那一步。两个异常对前端是
    同一条路（8888 跳登录页）。
    """
    phone = await service.login(a_login())
    laptop = await service.login(a_login())
    me = await service.resolve(laptop.access_token)

    await online.kick_device(me, (await service.resolve(phone.access_token)).sid)

    with pytest.raises(InvalidRefreshToken):
        await service.refresh(phone.refresh_token)


async def test_refreshing_a_device_that_is_gone_is_refused(
    service: AuthService, raw: FakeAsyncRedis
) -> None:
    """刷新令牌还在、设备却没了，只可能是踢人正好落在续签中间。这时候不许把设备签回来。"""
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid
    await raw.delete(f"{PREFIX}:global:auth:device:{sid}")

    with pytest.raises(DeviceKicked):
        await service.refresh(token.refresh_token)


async def test_kicking_a_device_asks_the_frontend_to_log_in_again(
    service: AuthService, online: OnlineService
) -> None:
    """走 8888 而不是 9999：被踢的人该跳登录页，不该跑去续签。"""
    token = await service.login(a_login())
    me = await service.resolve(token.access_token)

    await online.kick_device(me, me.sid)

    with pytest.raises(NotAuthenticated):
        await service.resolve(token.access_token)


async def test_kicking_a_device_that_is_not_there_is_not_an_error(
    service: AuthService, online: OnlineService
) -> None:
    token = await service.login(a_login())
    me = await service.resolve(token.access_token)

    await online.kick_device(me, "never-existed")

    assert (await service.resolve(token.access_token)).user_id == ALICE.id


async def test_kicking_the_others_leaves_only_this_device(
    service: AuthService, online: OnlineService
) -> None:
    phone = await service.login(a_login())
    pad = await service.login(a_login())
    laptop = await service.login(a_login())
    me = await service.resolve(laptop.access_token)

    kicked = await online.kick_other_devices(me)

    assert kicked == 2
    assert len(await online.list_devices(me)) == 1
    for stale in (phone, pad):
        with pytest.raises(NotAuthenticated):
            await service.resolve(stale.access_token)


async def test_logging_out_takes_the_device_off_the_list(
    service: AuthService, online: OnlineService
) -> None:
    """登出之后这台还挂在"我的在线设备"里的话，用户会以为没登出成功。"""
    phone = await service.login(a_login())
    laptop = await service.login(a_login())
    me = await service.resolve(laptop.access_token)

    await service.logout(phone.access_token)

    assert [d.sid for d in await online.list_devices(me)] == [me.sid]


async def test_refreshing_stays_on_the_same_device(
    service: AuthService, online: OnlineService
) -> None:
    """续签换令牌不换设备，否则在线列表里每半小时多出一台。"""
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid

    renewed = await service.refresh(token.refresh_token)
    me = await service.resolve(renewed.access_token)

    assert me.sid == sid
    assert [d.sid for d in await online.list_devices(me)] == [sid]


async def test_refreshing_does_not_rewrite_when_the_device_logged_in(
    service: AuthService, online: OnlineService
) -> None:
    """登录时间、IP、浏览器说的是"这次登录"。被每次续签改写的话，列表里每台都显示刚刚登录。"""
    token = await service.login(a_login(), caller=Caller(ip="10.0.0.1", user_agent=CHROME_ON_MAC))
    me = await service.resolve(token.access_token)
    before = (await online.list_devices(me))[0]

    renewed = await service.refresh(token.refresh_token)
    after = (await online.list_devices(await service.resolve(renewed.access_token)))[0]

    assert after.device.login_at == before.device.login_at
    assert after.device.ip == "10.0.0.1"
    assert after.device.browser == "Chrome"


async def test_the_device_limit_pushes_out_the_oldest_login(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """配成 1 就是"顶号"：新登录把上一台挤下线。"""
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens, max_devices=1)
    phone = await service.login(a_login())

    laptop = await service.login(a_login())

    with pytest.raises(NotAuthenticated):
        await service.resolve(phone.access_token)
    assert (await service.resolve(laptop.access_token)).user_id == ALICE.id


async def test_the_device_limit_keeps_the_newest_ones(
    users: FakeUserService,
    tenants: FakeTenantService,
    tokens: TokenRepository,
    online: OnlineService,
) -> None:
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens, max_devices=2)
    oldest = await service.login(a_login())
    await service.login(a_login())

    newest = await service.login(a_login())
    me = await service.resolve(newest.access_token)

    assert len(await online.list_devices(me)) == 2
    with pytest.raises(NotAuthenticated):
        await service.resolve(oldest.access_token)


async def test_no_limit_by_default(service: AuthService) -> None:
    """默认不限：骨架不替使用者决定"你的用户只能登两台"。"""
    first = await service.login(a_login())
    for _ in range(4):
        await service.login(a_login())

    assert (await service.resolve(first.access_token)).user_id == ALICE.id


# --- IP 归属地和活跃时间 -------------------------------------------------------


async def test_the_login_ip_is_resolved_to_a_location(
    service: AuthService, online: OnlineService
) -> None:
    """归属地在登录时解析一次存进设备记录，展示时不再查地址库。"""
    token = await service.login(a_login(), caller=Caller(ip="10.0.0.1"))
    me = await service.resolve(token.access_token)

    [device] = await online.list_devices(me)

    # 没装地址库时内网地址仍然认得出来，这一段不需要外部数据
    assert device.device.location == LOCAL_ADDRESS


async def test_the_location_survives_a_refresh(service: AuthService, online: OnlineService) -> None:
    token = await service.login(a_login(), caller=Caller(ip="10.0.0.1"))

    renewed = await service.refresh(token.refresh_token)
    [device] = await online.list_devices(await service.resolve(renewed.access_token))

    assert device.device.location == LOCAL_ADDRESS


async def test_a_request_updates_the_last_seen_time(
    service: AuthService, online: OnlineService
) -> None:
    token = await service.login(a_login())
    me = await service.resolve(token.access_token)
    before = (await online.list_devices(me))[0].last_seen

    await asyncio.sleep(0.01)
    await service.resolve(token.access_token)

    assert (await online.list_devices(me))[0].last_seen > before


async def test_the_last_seen_time_can_be_turned_off(
    users: FakeUserService,
    tenants: FakeTenantService,
    tokens: TokenRepository,
    online: OnlineService,
) -> None:
    """关掉之后每个请求就不再多写一次 redis，代价是这一列停在登录那一刻。"""
    service = make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        tokens,
        track_last_seen=False,
    )
    token = await service.login(a_login())
    me = await service.resolve(token.access_token)
    before = (await online.list_devices(me))[0].last_seen

    await asyncio.sleep(0.01)
    await service.resolve(token.access_token)

    assert (await online.list_devices(me))[0].last_seen == before


# --- 闲置超时 ---------------------------------------------------------------

IDLE_TIMEOUT = timedelta(minutes=15)


def make_idle_service(
    users: FakeUserService, tenants: FakeTenantService, redis: FakePrefixedRedis
) -> AuthService:
    """配了闲置超时的一套。仓储自己重建一份，`tokens` 那个 fixture 没开这个开关。

    阈值两处都要给：仓储那一份是兜底，只对加这个字段之前签发的老会话生效；新签的会话认的
    是签发它的那个端配的那一份（`sys_client.active_timeout`），所以假客户端也得配上。
    """
    tokens = TokenRepository(
        redis,
        refresh_ttl=timedelta(days=7),
        access_ttl=timedelta(minutes=30),
        idle_timeout=IDLE_TIMEOUT,
    )
    return make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        tokens,
        clients=FakeClientService(idle_timeout=IDLE_TIMEOUT),
    )


async def go_idle(raw: FakeAsyncRedis, sid: str, *, minutes: int) -> None:
    """把最近活跃时间改成 minutes 分钟前。等真的过这么久没法测。"""
    stale = datetime.now(UTC) - timedelta(minutes=minutes)
    await raw.set(f"{PREFIX}:global:auth:seen:{sid}", stale.isoformat())


async def test_an_idle_session_stops_being_accepted(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    service = make_idle_service(users, tenants, redis)
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid

    await go_idle(raw, sid, minutes=20)

    with pytest.raises(SessionIdle):
        await service.resolve(token.access_token)


async def test_an_idle_session_cannot_be_refreshed_back_to_life(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    """只拦校验那条路不够：关掉页面放一夜的人，回来第一个动作就是拿刷新令牌续签。"""
    service = make_idle_service(users, tenants, redis)
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid

    await go_idle(raw, sid, minutes=20)

    with pytest.raises(SessionIdle):
        await service.refresh(token.refresh_token)


async def test_an_active_session_survives_past_the_idle_window(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    """每次请求都在续这条会话的命，一直在用的人不会因为登了很久被踢。"""
    service = make_idle_service(users, tenants, redis)
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid

    await go_idle(raw, sid, minutes=14)
    await service.resolve(token.access_token)
    await go_idle(raw, sid, minutes=14)

    assert (await service.resolve(token.access_token)).user_id == ALICE.id


async def test_refreshing_counts_as_activity(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    """续签本身就是一次活跃，把活跃时间刷成此刻。

    少了这一条，闲置时长会跨着一次次续签累积：每 30 分钟续一次的正常用户，续签那一刻的
    活跃时间还停在上一次请求，早晚有一次被判成闲置。
    """
    service = make_idle_service(users, tenants, redis)
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid
    await go_idle(raw, sid, minutes=14)

    await service.refresh(token.refresh_token)

    seen = datetime.fromisoformat(await raw.get(f"{PREFIX}:global:auth:seen:{sid}"))
    assert datetime.now(UTC) - seen < timedelta(minutes=1)


async def test_an_idle_session_takes_its_refresh_token_down_with_it(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    """闲置超时要的是重新输一次密码。刷新令牌留着的话，下一次续签又把它救回来了。"""
    service = make_idle_service(users, tenants, redis)
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid
    await go_idle(raw, sid, minutes=20)

    with pytest.raises(SessionIdle):
        await service.resolve(token.access_token)

    with pytest.raises(InvalidRefreshToken):
        await service.refresh(token.refresh_token)


async def test_without_the_setting_an_idle_session_still_works(
    service: AuthService, raw: FakeAsyncRedis
) -> None:
    """默认不判闲置。开关关着时行为必须一点没变。"""
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid

    await go_idle(raw, sid, minutes=60 * 24 * 3)

    assert (await service.resolve(token.access_token)).user_id == ALICE.id


async def test_a_kicked_device_does_not_come_back_through_last_seen(
    service: AuthService, online: OnlineService, raw: FakeAsyncRedis
) -> None:
    """活跃时间是盲写。写成"不存在就建"的话，被踢的设备会靠它在列表里复活。"""
    phone = await service.login(a_login())
    laptop = await service.login(a_login())
    me = await service.resolve(laptop.access_token)
    phone_sid = (await service.resolve(phone.access_token)).sid

    await online.kick_device(me, phone_sid)

    assert await raw.exists(f"{PREFIX}:global:auth:seen:{phone_sid}") == 0
    assert [d.sid for d in await online.list_devices(me)] == [me.sid]


# --- 同端互斥 -----------------------------------------------------------------


def make_exclusive(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository, device_type: str
) -> AuthService:
    return make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        tokens,
        clients=FakeClientService(device_type=device_type),
        exclusive_device_type=True,
    )


async def test_the_same_device_type_takes_over(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    service = make_exclusive(users, tenants, tokens, "pc")
    first = await service.login(a_login())

    second = await service.login(a_login())

    with pytest.raises(NotAuthenticated):
        await service.resolve(first.access_token)
    assert (await service.resolve(second.access_token)).user_id == ALICE.id


async def test_another_device_type_is_left_alone(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """互斥是按端算的，手机顶不掉电脑。"""
    on_pc = make_exclusive(users, tenants, tokens, "pc")
    on_phone = make_exclusive(users, tenants, tokens, "android")
    pc = await on_pc.login(a_login())

    phone = await on_phone.login(a_login())

    assert (await on_pc.resolve(pc.access_token)).user_id == ALICE.id
    assert (await on_phone.resolve(phone.access_token)).user_id == ALICE.id


class Interleaved:
    """把两次登录的"读在线列表"卡在同一刻，重现同一账号并发登录时的交错。

    fakeredis 上的命令不会让出控制权，`asyncio.gather` 两次登录会一个接一个跑完，碰不到
    这道缝。超时是为了规则改成不查列表时用例失败而不是挂死。
    """

    def __init__(self, tokens: TokenRepository, arrivals: int) -> None:
        self._tokens = tokens
        self._barrier = asyncio.Barrier(arrivals)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._tokens, name)

    async def list_devices(self, tenant_id: str, user_id: int) -> list[OnlineDevice]:
        async with asyncio.timeout(1):
            await self._barrier.wait()
        return await self._tokens.list_devices(tenant_id, user_id)


async def test_two_simultaneous_logins_do_not_kick_each_other(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """两次登录几乎同时完成时，各自读到的列表里都有对方。

    光凭"不是我自己"来筛的话两台会互相挤掉，两个人都是刚登录就掉线——只挤比自己旧的，
    才留得下一台。
    """
    service = make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        Interleaved(tokens, 2),  # type: ignore[arg-type]
        clients=FakeClientService(device_type="pc"),
        exclusive_device_type=True,
    )

    pair = await asyncio.gather(service.login(a_login()), service.login(a_login()))

    assert len([token for token in pair if await still_logged_in(service, token.access_token)]) == 1


async def still_logged_in(service: AuthService, token: str) -> bool:
    try:
        await service.resolve(token)
    except NotAuthenticated:
        return False
    return True


async def test_device_types_coexist_when_exclusivity_is_off(service: AuthService) -> None:
    """默认关着：一个人开两个浏览器窗口不该互相顶掉。"""
    first = await service.login(a_login())
    second = await service.login(a_login())

    assert (await service.resolve(first.access_token)).user_id == ALICE.id
    assert (await service.resolve(second.access_token)).user_id == ALICE.id


# --- 按端配的会话时长 -------------------------------------------------------
#
# `sys_client` 的 active_timeout / timeout 决定这个端签出来的会话闲置多久算下线、最长活
# 多久。这一组盯的就是那两列真的被读了——它们在很长一段时间里是能改能导出、但没人读的。


async def test_the_client_decides_how_long_the_session_lives(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """报出去的刷新令牌有效期跟着 `sys_client.timeout` 走，不是全局那个 7 天。"""
    service = make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        tokens,
        clients=FakeClientService(session_ttl=timedelta(hours=2)),
    )

    token = await service.login(a_login())

    assert token.refresh_expires_in == 7200


async def test_a_client_that_never_expires_reports_minus_one(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """`timeout = -1` 的端签出来的会话不设上限，跟着那一列和 sa-token 的约定报 -1。

    报 0 的话客户端拿它算下一次续签的时刻，算出来就是现在。
    """
    service = make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        tokens,
        clients=FakeClientService(session_ttl=None),
    )

    token = await service.login(a_login())

    assert token.refresh_expires_in == -1


async def test_a_session_shorter_than_the_access_token_shortens_it_too(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """端把 timeout 配得比访问令牌有效期还短时，访问令牌跟着缩短。

    不缩的话，装着会话的那个 key 会先于 `expires_at` 消失，而"过期"和"不认识"在前端是相反
    的两条路（9999 去续签、8888 跳登录页）；报出去的 expiresIn 也会是一个会话活不到的数字。
    """
    service = make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        tokens,
        access_ttl=timedelta(minutes=30),
        clients=FakeClientService(session_ttl=timedelta(minutes=5)),
    )

    token = await service.login(a_login())

    assert token.expires_in == 300


async def test_the_client_decides_when_a_session_counts_as_idle(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    """闲置阈值来自 `sys_client.active_timeout`，全局那个开关关着也照判。

    全局那一份靠 `Settings` 的 validator 在启动时挡住"配了阈值却没开活跃时间记录"，按端配
    的挡不住——值在库里，起服务的时候还没人读它。所以这条路必须自己把活跃时间写下来。
    """
    tokens = TokenRepository(redis, refresh_ttl=timedelta(days=7), access_ttl=timedelta(minutes=30))
    service = make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        tokens,
        clients=FakeClientService(idle_timeout=timedelta(minutes=15)),
        track_last_seen=False,
    )
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid

    await go_idle(raw, sid, minutes=20)

    with pytest.raises(SessionIdle):
        await service.resolve(token.access_token)


async def test_a_client_that_never_goes_idle_survives_the_global_threshold(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    """端配了"永不闲置超时"就压过全局阈值，否则那一列的 -1 等于没写。"""
    tokens = TokenRepository(
        redis,
        refresh_ttl=timedelta(days=7),
        access_ttl=timedelta(minutes=30),
        idle_timeout=IDLE_TIMEOUT,
    )
    service = make_service(
        users,
        tenants,
        FakeCaptchaService(enabled=False),
        tokens,
        clients=FakeClientService(idle_timeout=None),
    )
    token = await service.login(a_login())
    sid = (await service.resolve(token.access_token)).sid

    await go_idle(raw, sid, minutes=120)

    assert await service.resolve(token.access_token) is not None


async def test_changing_the_client_does_not_retime_sessions_already_online(
    users: FakeUserService, tenants: FakeTenantService, tokens: TokenRepository
) -> None:
    """时长是登录那一刻定下的，续签沿用它，不回头查 sys_client。

    续签请求里没有 clientId，而且改那两列只该对之后的新登录生效——已经在线的会话不该中途
    换一套时长。sa-token 同理。
    """
    clients = FakeClientService(session_ttl=timedelta(hours=2))
    service = make_service(
        users, tenants, FakeCaptchaService(enabled=False), tokens, clients=clients
    )
    token = await service.login(a_login())

    clients.session_ttl = timedelta(days=30)
    renewed = await service.refresh(token.refresh_token)

    assert renewed.refresh_expires_in == 7200

"""接口层测试，只验 HTTP 契约：入参校验、状态码、信封。

编排规则在 test_login.py / test_registration.py 覆盖过了，这里不重复测。
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.codes import Code
from app.main import app
from app.modules.auth.api.v1.routes import router as auth_router
from app.modules.auth.api.v1.routes.online_routes import router as online_router
from app.modules.auth.api.v1.routes.secure_route import SecureRoute
from app.modules.auth.dependencies import (
    get_auth_service,
    get_email_login,
    get_login_lockout,
    get_online_service,
    get_registration_service,
    get_sms_login,
)
from app.modules.auth.online import OnlineService
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from app.modules.client.exceptions import ClientDisabled, ClientNotFound
from app.modules.emailcode.exceptions import EmailCodeTooFrequent
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.smscode.exceptions import SmsCodeTooFrequent
from app.modules.tenant.dependencies import get_tenant_service
from app.modules.tenant.dto import TenantChoices, TenantOption
from app.modules.user.dependencies import get_user_service
from app.modules.user.exceptions import BadCredentials
from tests.encrypted_client import post_encrypted

from .conftest import (
    ALICE,
    ALICE_EMAIL,
    ALICE_PHONE,
    PC_CLIENT_ID,
    FakeCaptchaService,
    FakeClientService,
    FakeEmailCodeService,
    FakePermissionService,
    FakeSmsCodeService,
    FakeTenantService,
    FakeUserService,
    a_lockout,
    make_email_login,
    make_registration_service,
    make_service,
    make_sms_login,
)

VALID = {"username": "alice", "password": "s3cret"}


# 注册接口标了 @api_encrypt，发明文过去只会拿到 400
def post_register(client: TestClient, v1_prefix: str, **body: Any) -> Any:
    return post_encrypted(client, f"{v1_prefix}/auth/register", {**VALID, **body})


def test_every_auth_route_keeps_the_secure_route_class() -> None:
    """两个子路由合并成一个之后，route_class 不能丢。

    丢了的话强退那几条照样是 200，只是一条操作日志都不写；登录那条会拿密文当明文解析。
    """

    def walk(router: object) -> Iterator[object]:
        for route in router.routes:  # type: ignore[attr-defined]
            inner = getattr(route, "original_router", None)
            if inner is None:
                yield route
            else:
                yield from walk(inner)

    routes = list(walk(auth_router))

    assert len(routes) == 15
    assert all(isinstance(route, SecureRoute) for route in routes)


def test_the_fixed_online_paths_are_declared_before_the_sid_one() -> None:
    """others / all / user 排在 `/online/{token_id}` 后面的话，它们会被当成一个 sid 传进去。

    FastAPI 按声明顺序匹配，改不出 404，只会静悄悄地什么都踢不掉。
    """
    paths = [route.path for route in online_router.routes]  # type: ignore[attr-defined]

    catch_all = paths.index("/online/{token_id}")
    for fixed in ("/online/others", "/online/all", "/online/user/{user_id}"):
        assert paths.index(fixed) < catch_all


def test_registering_returns_the_new_account_in_the_envelope(
    auth_client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = post_register(auth_client, v1_prefix)

    assert response.status_code == 201
    body = response.json()
    assert body["code"] == "0000"
    assert body["data"] == {"user_id": users.new_user_id, "username": "alice"}


def test_the_password_never_comes_back(auth_client: TestClient, v1_prefix: str) -> None:
    response = post_register(auth_client, v1_prefix)

    assert "s3cret" not in response.text


def test_a_plaintext_registration_is_refused(auth_client: TestClient, v1_prefix: str) -> None:
    """理由同登录：明文也收的话，抓包的人挑不加密那条发就行了。"""
    response = auth_client.post(f"{v1_prefix}/auth/register", json=VALID)

    assert response.status_code == 400
    assert response.json()["msg"] == "该接口要求加密传输"


def test_a_closed_registration_is_a_403(client: TestClient, v1_prefix: str) -> None:
    closed = make_registration_service(
        FakeUserService(),
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        register_enabled=False,
    )
    app.dependency_overrides[get_registration_service] = lambda: closed

    response = post_register(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 403
    assert response.json()["code"] == "403"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("username", "a"),  # 太短
        ("username", "a" * 31),  # 超过注册表单的长度
        ("username", "1alice"),  # 数字开头，将来会和手机号登录混在一起
        ("username", "ali ce"),  # 空格
        ("username", "alice#1"),  # # 是软删除归档用的分隔符，放进来能抢占归档名
        ("password", "abc"),  # 太短
        ("password", "a" * 31),  # 太长
        ("password", "密" * 25),  # 25 个字符没超上限，75 字节超了 bcrypt 的 72
    ],
)
def test_bad_input_is_rejected_before_the_use_case(
    auth_client: TestClient, v1_prefix: str, users: FakeUserService, field: str, value: str
) -> None:
    response = post_register(auth_client, v1_prefix, **{field: value})

    assert response.status_code == 422
    assert users.created == []


def test_the_tenant_is_optional(auth_client: TestClient, v1_prefix: str) -> None:
    """不传就落在默认租户下，没开多租户的部署前端不用管这个字段。"""
    response = post_register(auth_client, v1_prefix)

    assert response.status_code == 201


# --- 登录 -------------------------------------------------------------------
#
# 这一段验的全是和前端 skyroc-admin 的字段级约定。改红了先去看前端的 Api.Auth 还认不认，
# 别直接改断言。

CREDENTIALS = {
    "userName": "alice",
    "password": "s3cret",
    "clientId": PC_CLIENT_ID,
    "grantType": "password",
}


# 登录接口标了 @api_encrypt，发明文过去只会拿到 400
def login(client: TestClient, v1_prefix: str, **body: Any) -> Any:
    return post_encrypted(client, f"{v1_prefix}/auth/login", {**CREDENTIALS, **body})


def test_logging_in_returns_the_two_tokens_the_frontend_reads(
    auth_client: TestClient, v1_prefix: str
) -> None:
    response = login(auth_client, v1_prefix)

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "0000"
    assert sorted(body["data"]) == ["expiresIn", "refreshExpiresIn", "refreshToken", "token"]


def test_the_response_says_when_the_tokens_expire(auth_client: TestClient, v1_prefix: str) -> None:
    """不给有效期的话，客户端只能等一次 401 才知道该续签，每张令牌过期都多赔一个往返。"""
    data = login(auth_client, v1_prefix).json()["data"]

    assert data["expiresIn"] == int(timedelta(minutes=30).total_seconds())
    assert data["refreshExpiresIn"] == int(timedelta(days=7).total_seconds())


def test_the_username_field_is_camel_case(auth_client: TestClient, v1_prefix: str) -> None:
    """前端把表单对象原样发过来，蛇形的 username 它不会发。"""
    body = {**CREDENTIALS, "user_name": CREDENTIALS["userName"]}
    del body["userName"]

    response = post_encrypted(auth_client, f"{v1_prefix}/auth/login", body)

    assert response.status_code == 422


@pytest.mark.parametrize("field", ["clientId", "grantType"])
def test_the_client_fields_are_required(
    auth_client: TestClient, v1_prefix: str, users: FakeUserService, field: str
) -> None:
    """两个都是必填，和 RuoYi LoginBody 一致。不传就不知道这次登录是从哪个端来的。"""
    body = {key: value for key, value in CREDENTIALS.items() if key != field}

    response = post_encrypted(auth_client, f"{v1_prefix}/auth/login", body)

    assert response.status_code == 422
    assert users.verified == []


def test_too_many_logins_from_one_ip_is_a_429(auth_client: TestClient, v1_prefix: str) -> None:
    """连错锁定按账号计数，换个账号就是新的额度；拿账号字典轮着试的机器人只有这条挡得住。

    所以这里每次换一个账号名：换了还能被拦下，才说明限的是 IP 而不是账号。
    """
    for index in range(10):
        assert login(auth_client, v1_prefix, userName=f"user{index}").status_code == 200

    response = login(auth_client, v1_prefix, userName="user10")

    assert response.status_code == 429


def test_a_grant_type_nobody_implements_is_rejected(
    auth_client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    """第三方登录还没做，`grantType: social` 没有对应的请求体变体。

    422 而不是 400：支持哪几种是请求体那个联合的成员决定的，用例里没有这个判断。
    """
    response = login(auth_client, v1_prefix, grantType="social")

    assert response.status_code == 422
    assert users.verified == []


# --- 邮箱验证码登录 -----------------------------------------------------------

EMAIL_CREDENTIALS = {
    "email": ALICE_EMAIL,
    "emailCode": "123456",
    "clientId": PC_CLIENT_ID,
    "grantType": "email",
}


def login_by_email(client: TestClient, v1_prefix: str, **body: Any) -> Any:
    return post_encrypted(client, f"{v1_prefix}/auth/login", {**EMAIL_CREDENTIALS, **body})


def test_email_login_returns_the_same_token_shape(auth_client: TestClient, v1_prefix: str) -> None:
    """两种登录方式的响应体必须一模一样，前端只认一个 LoginToken。"""
    response = login_by_email(auth_client, v1_prefix)

    assert response.status_code == 200
    assert sorted(response.json()["data"]) == [
        "expiresIn",
        "refreshExpiresIn",
        "refreshToken",
        "token",
    ]


@pytest.mark.parametrize("email", ["not-an-email", "a@b", "带空格 @example.com", ""])
def test_a_malformed_address_never_reaches_the_use_case(
    auth_client: TestClient, v1_prefix: str, users: FakeUserService, email: str
) -> None:
    response = login_by_email(auth_client, v1_prefix, email=email)

    assert response.status_code == 422
    assert users.by_email == []


def test_a_password_body_cannot_borrow_the_email_tag(
    auth_client: TestClient, v1_prefix: str
) -> None:
    """挂着 email 的 tag 却送账号密码，不该被当成一次密码登录。

    每种方式的必填字段是分开声明的，改错 tag 会当场 422，而不是走进另一条路。
    """
    body = {**CREDENTIALS, "grantType": "email"}

    response = post_encrypted(auth_client, f"{v1_prefix}/auth/login", body)

    assert response.status_code == 422


# --- 发邮箱验证码 -------------------------------------------------------------


def send_code(client: TestClient, v1_prefix: str, **body: Any) -> Any:
    return client.post(f"{v1_prefix}/auth/email/code", json={"email": ALICE_EMAIL, **body})


def test_sending_a_code_returns_an_empty_envelope(
    auth_client: TestClient, v1_prefix: str, codes: FakeEmailCodeService
) -> None:
    response = send_code(auth_client, v1_prefix)

    assert response.status_code == 200
    assert response.json()["code"] == "0000"
    assert codes.sent == [ALICE_EMAIL]


def test_an_unregistered_address_looks_exactly_the_same(client: TestClient, v1_prefix: str) -> None:
    """响应必须和注册过的地址完全一致，否则这就是个不要凭据的邮箱枚举接口。"""
    codes = FakeEmailCodeService()
    app.dependency_overrides[get_email_login] = lambda: make_email_login(
        FakeUserService(has_email=False), codes
    )

    response = send_code(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["code"] == "0000"
    assert codes.sent == []


def test_sending_too_often_is_a_429(client: TestClient, v1_prefix: str) -> None:
    """429 而不是 400：请求本身没毛病，等一会儿同样的请求就能成功。"""
    codes = FakeEmailCodeService(send_error=EmailCodeTooFrequent(ALICE_EMAIL, 60))
    app.dependency_overrides[get_email_login] = lambda: make_email_login(FakeUserService(), codes)

    response = send_code(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 429
    assert response.json()["code"] == "429"
    # 还要等几秒是每次算出来的，映射表里填不了，靠异常实例带上来
    assert response.headers["retry-after"] == "60"


def test_blasting_codes_from_one_ip_is_a_429(
    auth_client: TestClient, v1_prefix: str, codes: FakeEmailCodeService
) -> None:
    """emailcode 那道冷却按邮箱算，换个地址就是一份新的冷却位，一个 IP 照样能一直发信。

    所以这里每次换一个地址：换了还能被拦下，才说明这条限的是 IP。
    """
    for index in range(5):
        address = f"user{index}@example.com"
        assert send_code(auth_client, v1_prefix, email=address).status_code == 200

    response = send_code(auth_client, v1_prefix, email="user5@example.com")

    assert response.status_code == 429
    # 被拦下的那次一封信都不该发出去
    assert len(codes.sent) == 5


@pytest.mark.parametrize("email", ["not-an-email", "a@b"])
def test_a_malformed_address_is_not_worth_a_lookup(
    auth_client: TestClient, v1_prefix: str, users: FakeUserService, email: str
) -> None:
    response = send_code(auth_client, v1_prefix, email=email)

    assert response.status_code == 422
    assert users.existence_checks == []


# --- 手机验证码登录 -----------------------------------------------------------

SMS_CREDENTIALS = {
    "phone": ALICE_PHONE,
    "smsCode": "123456",
    "clientId": PC_CLIENT_ID,
    "grantType": "sms",
}


def login_by_sms(client: TestClient, v1_prefix: str, **body: Any) -> Any:
    return post_encrypted(client, f"{v1_prefix}/auth/login", {**SMS_CREDENTIALS, **body})


def test_sms_login_returns_the_same_token_shape(auth_client: TestClient, v1_prefix: str) -> None:
    """三种登录方式的响应体必须一模一样，前端只认一个 LoginToken。"""
    response = login_by_sms(auth_client, v1_prefix)

    assert response.status_code == 200
    assert sorted(response.json()["data"]) == [
        "expiresIn",
        "refreshExpiresIn",
        "refreshToken",
        "token",
    ]


@pytest.mark.parametrize("phone", ["1380013800", "138001380000", "12800138000", "abc", ""])
def test_a_malformed_number_never_reaches_the_use_case(
    auth_client: TestClient, v1_prefix: str, users: FakeUserService, phone: str
) -> None:
    response = login_by_sms(auth_client, v1_prefix, phone=phone)

    assert response.status_code == 422
    assert users.by_phone == []


def test_a_password_body_cannot_borrow_the_sms_tag(auth_client: TestClient, v1_prefix: str) -> None:
    """挂着 sms 的 tag 却送账号密码，不该被当成一次密码登录。"""
    body = {**CREDENTIALS, "grantType": "sms"}

    response = post_encrypted(auth_client, f"{v1_prefix}/auth/login", body)

    assert response.status_code == 422


# --- 发手机验证码 -------------------------------------------------------------


def send_sms_code(client: TestClient, v1_prefix: str, **body: Any) -> Any:
    return client.post(f"{v1_prefix}/auth/sms/code", json={"phone": ALICE_PHONE, **body})


def test_sending_a_sms_code_returns_an_empty_envelope(
    auth_client: TestClient, v1_prefix: str, sms_codes: FakeSmsCodeService
) -> None:
    response = send_sms_code(auth_client, v1_prefix)

    assert response.status_code == 200
    assert response.json()["code"] == "0000"
    assert sms_codes.sent == [ALICE_PHONE]


def test_an_unregistered_number_looks_exactly_the_same(client: TestClient, v1_prefix: str) -> None:
    """响应必须和注册过的号码完全一致，否则这就是个不要凭据的手机号枚举接口。"""
    sms_codes = FakeSmsCodeService()
    app.dependency_overrides[get_sms_login] = lambda: make_sms_login(
        FakeUserService(has_phone=False), sms_codes
    )

    response = send_sms_code(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["code"] == "0000"
    assert sms_codes.sent == []


def test_sending_sms_too_often_is_a_429(client: TestClient, v1_prefix: str) -> None:
    """429 而不是 400：请求本身没毛病，等一会儿同样的请求就能成功。"""
    sms_codes = FakeSmsCodeService(send_error=SmsCodeTooFrequent(ALICE_PHONE, 60))
    app.dependency_overrides[get_sms_login] = lambda: make_sms_login(FakeUserService(), sms_codes)

    response = send_sms_code(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 429
    assert response.json()["code"] == "429"


def test_blasting_sms_codes_from_one_ip_is_a_429(
    auth_client: TestClient, v1_prefix: str, sms_codes: FakeSmsCodeService
) -> None:
    """换着号码刷出来的是真金白银的短信账单，按号码的那道冷却拦不住。"""
    for index in range(5):
        number = f"1380013800{index}"
        assert send_sms_code(auth_client, v1_prefix, phone=number).status_code == 200

    response = send_sms_code(auth_client, v1_prefix, phone="13800138009")

    assert response.status_code == 429
    assert len(sms_codes.sent) == 5


@pytest.mark.parametrize("phone", ["1380013800", "12800138000"])
def test_a_malformed_number_is_not_worth_a_lookup(
    auth_client: TestClient, v1_prefix: str, users: FakeUserService, phone: str
) -> None:
    response = send_sms_code(auth_client, v1_prefix, phone=phone)

    assert response.status_code == 422
    assert users.phone_checks == []


def test_an_unknown_client_says_nothing_about_which_clients_exist(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """挨个试 client_id 就能把部署开了哪些端问出来，所以"没这个端"和"没开通"是同一句话。"""
    refusing = make_service(
        FakeUserService(),
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        clients=FakeClientService(error=ClientNotFound(PC_CLIENT_ID)),
    )
    app.dependency_overrides[get_auth_service] = lambda: refusing

    response = login(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 400
    assert response.json()["msg"] == "客户端认证类型异常"


def test_a_disabled_client_is_a_403(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """403 而不是 400：请求没毛病，是这个端被管理员停了，换参数重发也没用。"""
    refusing = make_service(
        FakeUserService(),
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        clients=FakeClientService(error=ClientDisabled(PC_CLIENT_ID)),
    )
    app.dependency_overrides[get_auth_service] = lambda: refusing

    response = login(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 403


def test_a_plaintext_login_is_refused(auth_client: TestClient, v1_prefix: str) -> None:
    """明文也收的话加密就是可选的，抓包的人挑不加密那条发就行了。"""
    response = auth_client.post(f"{v1_prefix}/auth/login", json=CREDENTIALS)

    assert response.status_code == 400
    assert response.json()["msg"] == "该接口要求加密传输"


def test_the_password_never_comes_back_from_login(auth_client: TestClient, v1_prefix: str) -> None:
    response = login(auth_client, v1_prefix)

    assert "s3cret" not in response.text


def test_bad_credentials_are_a_401_without_a_flow_code(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """登录失败只该弹个 msg。给 8888 的话，登录页会拿它再触发一次"跳登录页"。"""
    users = FakeUserService(credentials_error=BadCredentials("alice"))
    refusing = make_service(users, FakeTenantService(), FakeCaptchaService(enabled=False), tokens)
    app.dependency_overrides[get_auth_service] = lambda: refusing

    response = login(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 401
    assert response.json()["code"] == "401"


# --- 令牌校验和续签 -----------------------------------------------------------


def test_an_unknown_token_asks_the_frontend_to_log_out(
    auth_client: TestClient, v1_prefix: str
) -> None:
    response = auth_client.get(f"{v1_prefix}/auth/online", headers={"Authorization": "Bearer nope"})

    assert response.status_code == 401
    assert response.json()["code"] == Code.LOGOUT


def test_an_expired_token_asks_the_frontend_to_refresh(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """9999 和 8888 走的是两条完全不同的路，这里盯着别串号。"""
    expiring = make_service(
        FakeUserService(),
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        access_ttl=timedelta(seconds=-1),
    )
    app.dependency_overrides[get_auth_service] = lambda: expiring
    token = login(client, v1_prefix).json()["data"]["token"]

    response = client.get(f"{v1_prefix}/auth/online", headers={"Authorization": f"Bearer {token}"})

    app.dependency_overrides.clear()
    assert response.status_code == 401
    assert response.json()["code"] == Code.TOKEN_EXPIRED


def test_refreshing_returns_a_new_pair(auth_client: TestClient, v1_prefix: str) -> None:
    issued = login(auth_client, v1_prefix).json()["data"]

    response = auth_client.post(
        f"{v1_prefix}/auth/refreshToken", json={"refreshToken": issued["refreshToken"]}
    )

    assert response.status_code == 200
    assert response.json()["data"]["token"] != issued["token"]


def test_a_failed_refresh_never_asks_for_another_refresh(
    auth_client: TestClient, v1_prefix: str
) -> None:
    """续签接口回 9999 的话，前端会拿它去续签，自己触发自己，无限重试。"""
    response = auth_client.post(f"{v1_prefix}/auth/refreshToken", json={"refreshToken": "nope"})

    assert response.status_code == 401
    assert response.json()["code"] == Code.LOGOUT


def test_logging_out_invalidates_the_token(auth_client: TestClient, v1_prefix: str) -> None:
    token = login(auth_client, v1_prefix).json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}

    logout = auth_client.post(f"{v1_prefix}/auth/logout", headers=headers)

    assert logout.status_code == 200
    assert auth_client.get(f"{v1_prefix}/auth/online", headers=headers).status_code == 401


def test_logging_out_without_a_token_still_succeeds(
    auth_client: TestClient, v1_prefix: str
) -> None:
    """令牌过期后点退出不该拿到 401——前端会把它当成"要跳登录页"，又跑一遍登出。"""
    response = auth_client.post(f"{v1_prefix}/auth/logout")

    assert response.status_code == 200


def test_logging_out_with_a_stale_token_still_succeeds(
    auth_client: TestClient, v1_prefix: str
) -> None:
    response = auth_client.post(
        f"{v1_prefix}/auth/logout", headers={"Authorization": "Bearer nope"}
    )

    assert response.status_code == 200


# --- 在线设备 ---------------------------------------------------------------


def test_the_device_list_comes_back_in_the_frontend_shape(
    auth_client: TestClient, v1_prefix: str
) -> None:
    token = login(auth_client, v1_prefix).json()["data"]["token"]

    response = auth_client.get(
        f"{v1_prefix}/auth/online", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    [device] = response.json()["data"]
    assert device["isCurrent"] is True
    assert device["userName"] == ALICE.username
    assert isinstance(device["tokenId"], str)


def test_the_device_list_never_leaks_a_usable_token(
    auth_client: TestClient, v1_prefix: str
) -> None:
    """tokenId 是设备标识，不是 Bearer 令牌。漏出去等于把登录态发给了每一个能看到列表的人。"""
    token = login(auth_client, v1_prefix).json()["data"]["token"]

    response = auth_client.get(
        f"{v1_prefix}/auth/online", headers={"Authorization": f"Bearer {token}"}
    )

    assert token not in response.text


def test_the_device_list_needs_a_token(auth_client: TestClient, v1_prefix: str) -> None:
    response = auth_client.get(f"{v1_prefix}/auth/online")

    assert response.status_code == 401
    assert response.json()["code"] == Code.LOGOUT


def test_kicking_a_device_invalidates_it(auth_client: TestClient, v1_prefix: str) -> None:
    phone = login(auth_client, v1_prefix).json()["data"]["token"]
    laptop = login(auth_client, v1_prefix).json()["data"]["token"]
    devices = auth_client.get(
        f"{v1_prefix}/auth/online", headers={"Authorization": f"Bearer {laptop}"}
    ).json()["data"]
    [phone_id] = [d["tokenId"] for d in devices if not d["isCurrent"]]

    response = auth_client.delete(
        f"{v1_prefix}/auth/online/{phone_id}", headers={"Authorization": f"Bearer {laptop}"}
    )

    assert response.status_code == 200
    assert response.json()["code"] == "0000"
    probe = auth_client.get(
        f"{v1_prefix}/auth/online", headers={"Authorization": f"Bearer {phone}"}
    )
    assert probe.status_code == 401
    assert probe.json()["code"] == Code.LOGOUT


def test_kicking_the_others_reports_how_many_went_down(
    auth_client: TestClient, v1_prefix: str
) -> None:
    login(auth_client, v1_prefix)
    login(auth_client, v1_prefix)
    laptop = login(auth_client, v1_prefix).json()["data"]["token"]

    response = auth_client.delete(
        f"{v1_prefix}/auth/online/others", headers={"Authorization": f"Bearer {laptop}"}
    )

    assert response.status_code == 200
    assert response.json()["data"] == 2


def test_kicking_the_others_is_not_read_as_a_device_id(
    auth_client: TestClient, v1_prefix: str
) -> None:
    """/online/others 要排在 /online/{token_id} 前面，否则 others 会被当成一个 sid。"""
    phone = login(auth_client, v1_prefix).json()["data"]["token"]
    laptop = login(auth_client, v1_prefix).json()["data"]["token"]

    auth_client.delete(
        f"{v1_prefix}/auth/online/others", headers={"Authorization": f"Bearer {laptop}"}
    )

    assert (
        auth_client.get(
            f"{v1_prefix}/auth/online", headers={"Authorization": f"Bearer {phone}"}
        ).status_code
        == 401
    )


# --- 管理端强退 ---------------------------------------------------------------


def as_operator() -> FakePermissionService:
    """签发令牌时给一条通配符。

    管理端那几条现在卡 `monitor:online:*`，授权是登录那一步算进会话的：不给的话请求停在
    权限依赖上，被测的那段逻辑一行都跑不到。
    """
    return FakePermissionService([ALL_PERMISSIONS])


def use_sessions(service: AuthService, tokens: TokenRepository) -> None:
    """把登录和在线会话两条路接到同一个令牌仓储上。

    只换 `get_auth_service` 的话，`/online` 那几条会落到真实装配上，读的是本机 redis 而不是
    这个用例刚登进去的那几台设备。
    """
    app.dependency_overrides[get_auth_service] = lambda: service
    app.dependency_overrides[get_online_service] = lambda: OnlineService(tokens)


def test_an_ordinary_account_cannot_manage_someone_elses_sessions(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """登录了不等于管得了别人：没有 `monitor:online:batchLogout` 就是 403。"""
    users = FakeUserService()
    service = make_service(users, FakeTenantService(), FakeCaptchaService(enabled=False), tokens)
    use_sessions(service, tokens)
    app.dependency_overrides[get_user_service] = lambda: users
    token = login(client, v1_prefix).json()["data"]["token"]

    response = client.delete(
        f"{v1_prefix}/auth/online/user/{ALICE.id}", headers={"Authorization": f"Bearer {token}"}
    )

    app.dependency_overrides.clear()
    assert response.status_code == 403


def test_a_super_admin_can_force_an_account_offline(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    users = FakeUserService()
    service = make_service(
        users,
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        permissions=as_operator(),
    )
    use_sessions(service, tokens)
    app.dependency_overrides[get_user_service] = lambda: users
    victim = login(client, v1_prefix).json()["data"]["token"]
    admin = login(client, v1_prefix).json()["data"]["token"]

    response = client.delete(
        f"{v1_prefix}/auth/online/user/{ALICE.id}", headers={"Authorization": f"Bearer {admin}"}
    )

    assert response.status_code == 200
    assert response.json()["data"] == 2
    probe = client.get(f"{v1_prefix}/auth/online", headers={"Authorization": f"Bearer {victim}"})
    app.dependency_overrides.clear()
    assert probe.status_code == 401


def test_a_super_admin_can_force_a_single_session_offline(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """对应 RuoYi 的 forceLogout：从全站列表上挑一行踢掉，其余会话不受影响。"""
    users = FakeUserService()
    service = make_service(
        users,
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        permissions=as_operator(),
    )
    use_sessions(service, tokens)
    app.dependency_overrides[get_user_service] = lambda: users
    victim = login(client, v1_prefix).json()["data"]["token"]
    admin = login(client, v1_prefix).json()["data"]["token"]
    headers = {"Authorization": f"Bearer {admin}"}
    # 两次登录是同一个账号，靠 isCurrent 才分得出哪一行是被踢的那台
    rows = client.get(f"{v1_prefix}/auth/online", headers=headers).json()["data"]
    [victim_id] = [row["tokenId"] for row in rows if not row["isCurrent"]]

    response = client.delete(f"{v1_prefix}/auth/online/all/{victim_id}", headers=headers)

    assert response.status_code == 200
    probe = client.get(f"{v1_prefix}/auth/online", headers={"Authorization": f"Bearer {victim}"})
    survivor = client.get(f"{v1_prefix}/auth/online", headers=headers)
    app.dependency_overrides.clear()
    assert probe.status_code == 401
    assert survivor.status_code == 200


def test_an_ordinary_account_cannot_force_a_session_offline(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    users = FakeUserService()
    service = make_service(users, FakeTenantService(), FakeCaptchaService(enabled=False), tokens)
    use_sessions(service, tokens)
    app.dependency_overrides[get_user_service] = lambda: users
    token = login(client, v1_prefix).json()["data"]["token"]

    response = client.delete(
        f"{v1_prefix}/auth/online/all/whatever", headers={"Authorization": f"Bearer {token}"}
    )

    app.dependency_overrides.clear()
    assert response.status_code == 403


def test_the_admin_device_list_is_not_read_as_a_device_id(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """/online/user/{id} 要排在 /online/{token_id} 前面，否则 user 会被当成一个 sid。"""
    users = FakeUserService()
    service = make_service(
        users,
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        permissions=as_operator(),
    )
    use_sessions(service, tokens)
    app.dependency_overrides[get_user_service] = lambda: users
    token = login(client, v1_prefix).json()["data"]["token"]

    response = client.get(
        f"{v1_prefix}/auth/online/user/{ALICE.id}", headers={"Authorization": f"Bearer {token}"}
    )

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert len(response.json()["data"]) == 1


def test_the_tenant_online_list_comes_back_paged(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    users = FakeUserService()
    service = make_service(
        users,
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        permissions=as_operator(),
    )
    use_sessions(service, tokens)
    app.dependency_overrides[get_user_service] = lambda: users
    login(client, v1_prefix)
    admin = login(client, v1_prefix).json()["data"]["token"]

    response = client.get(
        f"{v1_prefix}/auth/online/all?size=1", headers={"Authorization": f"Bearer {admin}"}
    )

    app.dependency_overrides.clear()
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["total"] == 2
    assert len(body["records"]) == 1
    assert body["size"] == 1


def test_the_tenant_online_list_needs_the_online_list_permission(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    users = FakeUserService()
    service = make_service(users, FakeTenantService(), FakeCaptchaService(enabled=False), tokens)
    use_sessions(service, tokens)
    app.dependency_overrides[get_user_service] = lambda: users
    token = login(client, v1_prefix).json()["data"]["token"]

    response = client.get(
        f"{v1_prefix}/auth/online/all", headers={"Authorization": f"Bearer {token}"}
    )

    app.dependency_overrides.clear()
    assert response.status_code == 403


def test_the_tenant_online_list_never_leaks_a_usable_token(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """RuoYi 的同一张列表把 token 明文当 tokenId 发出去，看得到列表就等于拿到所有人的登录态。"""
    users = FakeUserService()
    service = make_service(
        users,
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        permissions=as_operator(),
    )
    use_sessions(service, tokens)
    app.dependency_overrides[get_user_service] = lambda: users
    victim = login(client, v1_prefix).json()["data"]["token"]
    admin = login(client, v1_prefix).json()["data"]["token"]

    response = client.get(
        f"{v1_prefix}/auth/online/all", headers={"Authorization": f"Bearer {admin}"}
    )

    app.dependency_overrides.clear()
    assert victim not in response.text
    assert admin not in response.text


def test_the_tenant_online_list_filters_by_the_camel_case_names(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """筛选参数叫 ipaddr / userName，跟 RuoYi 的在线用户列表一致。"""
    users = FakeUserService()
    service = make_service(
        users,
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        permissions=as_operator(),
    )
    use_sessions(service, tokens)
    app.dependency_overrides[get_user_service] = lambda: users
    admin = login(client, v1_prefix).json()["data"]["token"]
    headers = {"Authorization": f"Bearer {admin}"}

    hit = client.get(f"{v1_prefix}/auth/online/all?userName={ALICE.username}", headers=headers)
    miss = client.get(f"{v1_prefix}/auth/online/all?ipaddr=8.8.8.8", headers=headers)

    app.dependency_overrides.clear()
    assert hit.json()["data"]["total"] == 1
    assert miss.json()["data"]["total"] == 0


# --- 登录页的租户下拉框 -------------------------------------------------------

HQ = TenantOption(tenant_id="000000", company_name="总部", domain="hq.example.com")


def get_tenants(client: TestClient, v1_prefix: str, **kwargs: Any) -> Any:
    return client.get(f"{v1_prefix}/auth/tenant/list", **kwargs)


def test_the_tenant_list_uses_the_field_names_the_frontend_reads(
    client: TestClient, v1_prefix: str
) -> None:
    """字段名对齐 RuoYi 的 LoginTenantVo，改一个前端就取不到值了。"""
    tenants = FakeTenantService(choices=TenantChoices(enabled=True, options=[HQ]))
    app.dependency_overrides[get_tenant_service] = lambda: tenants

    response = get_tenants(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["data"] == {
        "tenantEnabled": True,
        "voList": [{"tenantId": "000000", "companyName": "总部", "domain": "hq.example.com"}],
    }


def test_the_tenant_list_needs_no_token(client: TestClient, v1_prefix: str) -> None:
    """登录页在拿到令牌之前就要调它，要求登录的话谁都选不了租户。"""
    tenants = FakeTenantService(choices=TenantChoices(enabled=True, options=[HQ]))
    app.dependency_overrides[get_tenant_service] = lambda: tenants

    response = get_tenants(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert tenants.listed == [("testserver", False)]


def test_a_single_tenant_deployment_says_the_switch_is_off(
    client: TestClient, v1_prefix: str
) -> None:
    tenants = FakeTenantService(choices=TenantChoices(enabled=False, options=[]))
    app.dependency_overrides[get_tenant_service] = lambda: tenants

    response = get_tenants(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.json()["data"] == {"tenantEnabled": False, "voList": []}


def test_the_referer_decides_which_domain_the_login_page_is_on(
    client: TestClient, v1_prefix: str
) -> None:
    """本地用 hosts 配虚拟域名调试时，Host 头是 dev server 的，真实域名只在 Referer 里。"""
    tenants = FakeTenantService()
    app.dependency_overrides[get_tenant_service] = lambda: tenants

    get_tenants(client, v1_prefix, headers={"Referer": "http://branch.example.com:5173/login"})

    app.dependency_overrides.clear()
    assert tenants.listed == [("branch.example.com", False)]


def test_a_stale_token_is_treated_as_anonymous(auth_client: TestClient, v1_prefix: str) -> None:
    """令牌过期就跳登录页的话，登录页自己又要调这个接口，转不出去。"""
    tenants = FakeTenantService(choices=TenantChoices(enabled=True, options=[HQ]))
    app.dependency_overrides[get_tenant_service] = lambda: tenants

    response = get_tenants(auth_client, v1_prefix, headers={"Authorization": "Bearer nope"})

    assert response.status_code == 200
    assert tenants.listed == [("testserver", False)]


def test_a_super_admin_is_not_narrowed_down_to_one_domain(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """超管在别家的域名下也要看得到全部租户，否则他管不了那家。"""
    users = FakeUserService(super_admin=True)
    tenants = FakeTenantService(choices=TenantChoices(enabled=True, options=[HQ]))
    service = make_service(users, FakeTenantService(), FakeCaptchaService(enabled=False), tokens)
    app.dependency_overrides[get_auth_service] = lambda: service
    app.dependency_overrides[get_user_service] = lambda: users
    app.dependency_overrides[get_tenant_service] = lambda: tenants
    admin = login(client, v1_prefix).json()["data"]["token"]

    get_tenants(client, v1_prefix, headers={"Authorization": f"Bearer {admin}"})

    app.dependency_overrides.clear()
    assert tenants.listed == [("testserver", True)]


def test_an_ordinary_account_is_still_narrowed_down_by_domain(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    users = FakeUserService(super_admin=False)
    tenants = FakeTenantService(choices=TenantChoices(enabled=True, options=[HQ]))
    service = make_service(users, FakeTenantService(), FakeCaptchaService(enabled=False), tokens)
    app.dependency_overrides[get_auth_service] = lambda: service
    app.dependency_overrides[get_user_service] = lambda: users
    app.dependency_overrides[get_tenant_service] = lambda: tenants
    token = login(client, v1_prefix).json()["data"]["token"]

    get_tenants(client, v1_prefix, headers={"Authorization": f"Bearer {token}"})

    app.dependency_overrides.clear()
    assert tenants.listed == [("testserver", False)]


# --- 解锁 ---------------------------------------------------------------------


def test_unlocking_clears_the_counter_of_the_identity_in_the_path(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """对应 RuoYi 的 `/monitor/logininfor/unlock/{userName}`，挪到了 auth 下面。"""
    users = FakeUserService(credentials_error=BadCredentials(ALICE.username))
    lockout = a_lockout()
    service = make_service(
        users,
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        lockout=lockout,
        permissions=as_operator(),
    )
    app.dependency_overrides[get_auth_service] = lambda: service
    app.dependency_overrides[get_user_service] = lambda: users
    app.dependency_overrides[get_login_lockout] = lambda: lockout
    # 先真的输错一次把计数攒起来，再换成正确的凭据登进来当管理员
    login(client, v1_prefix)
    users.credentials_error = None
    admin = login(client, v1_prefix).json()["data"]["token"]
    # 登录成功会清零，所以再输错一次，让解锁那下有东西可删
    users.credentials_error = BadCredentials(ALICE.username)
    login(client, v1_prefix)

    response = client.delete(
        f"{v1_prefix}/auth/lockout/{ALICE.username}",
        headers={"Authorization": f"Bearer {admin}"},
    )

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["data"] is True


def test_an_ordinary_account_cannot_unlock_anyone(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    users = FakeUserService()
    service = make_service(users, FakeTenantService(), FakeCaptchaService(enabled=False), tokens)
    app.dependency_overrides[get_auth_service] = lambda: service
    app.dependency_overrides[get_user_service] = lambda: users
    app.dependency_overrides[get_login_lockout] = lambda: a_lockout()
    token = login(client, v1_prefix).json()["data"]["token"]

    response = client.delete(
        f"{v1_prefix}/auth/lockout/{ALICE.username}",
        headers={"Authorization": f"Bearer {token}"},
    )

    app.dependency_overrides.clear()
    assert response.status_code == 403

"""接口层测试，只验 HTTP 契约：入参校验、状态码、信封。

编排规则在 test_service.py 覆盖过了，这里不重复测。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.codes import Code
from app.main import app
from app.modules.auth.dependencies import get_auth_service
from app.modules.auth.repository import TokenRepository
from app.modules.user.exceptions import BadCredentials

from .conftest import ALICE, FakeCaptchaService, FakeTenantService, FakeUserService, make_service

VALID = {"username": "alice", "password": "s3cret"}


def post_register(client: TestClient, v1_prefix: str, **body: Any) -> Any:
    return client.post(f"{v1_prefix}/auth/register", json={**VALID, **body})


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


def test_a_closed_registration_is_a_403(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    closed = make_service(
        FakeUserService(),
        FakeTenantService(),
        FakeCaptchaService(enabled=False),
        tokens,
        register_enabled=False,
    )
    app.dependency_overrides[get_auth_service] = lambda: closed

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

CREDENTIALS = {"userName": "alice", "password": "s3cret"}


def login(client: TestClient, v1_prefix: str, **body: Any) -> Any:
    return client.post(f"{v1_prefix}/auth/login", json={**CREDENTIALS, **body})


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
    response = auth_client.post(
        f"{v1_prefix}/auth/login", json={"user_name": "alice", "password": "s3cret"}
    )

    assert response.status_code == 422


def test_the_password_never_comes_back_from_login(auth_client: TestClient, v1_prefix: str) -> None:
    response = login(auth_client, v1_prefix)

    assert "s3cret" not in response.text


def test_bad_credentials_are_a_401_without_a_flow_code(
    client: TestClient, v1_prefix: str, tokens: TokenRepository
) -> None:
    """登录失败只该弹个 msg。给 8888 的话，登录页会拿它再触发一次"跳登录页"。"""
    users = FakeUserService(authenticate_error=BadCredentials("alice"))
    refusing = make_service(users, FakeTenantService(), FakeCaptchaService(enabled=False), tokens)
    app.dependency_overrides[get_auth_service] = lambda: refusing

    response = login(client, v1_prefix)

    app.dependency_overrides.clear()
    assert response.status_code == 401
    assert response.json()["code"] == "401"


# --- 令牌校验和续签 -----------------------------------------------------------


def test_getting_user_info_needs_a_token(auth_client: TestClient, v1_prefix: str) -> None:
    response = auth_client.get(f"{v1_prefix}/auth/getUserInfo")

    assert response.status_code == 401
    # 8888：前端据此跳登录页
    assert response.json()["code"] == Code.LOGOUT


def test_getting_user_info_with_a_token_returns_the_frontend_shape(
    auth_client: TestClient, v1_prefix: str
) -> None:
    token = login(auth_client, v1_prefix).json()["data"]["token"]

    response = auth_client.get(
        f"{v1_prefix}/auth/getUserInfo", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "userId": str(ALICE.id),
        "userName": ALICE.username,
        "nickname": ALICE.nickname,
        # 角色和菜单模块还没做，恒为空。字段得在，前端无条件读它们。
        "roles": [],
        "buttons": [],
    }


def test_an_unknown_token_asks_the_frontend_to_log_out(
    auth_client: TestClient, v1_prefix: str
) -> None:
    response = auth_client.get(
        f"{v1_prefix}/auth/getUserInfo", headers={"Authorization": "Bearer nope"}
    )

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

    response = client.get(
        f"{v1_prefix}/auth/getUserInfo", headers={"Authorization": f"Bearer {token}"}
    )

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
    assert auth_client.get(f"{v1_prefix}/auth/getUserInfo", headers=headers).status_code == 401

"""解析令牌那一步会把身份放进数据层的上下文，之后 ORM 才补得上租户条件。

这里验的是上下文本身传得到、也不会串到下一个请求，不验拼接结果——那在
tests/infra/db/test_scoping.py。
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.tenant import get_current_tenant_id, set_current_tenant_id
from app.infra.db.identity import get_current_operator, set_current_operator
from app.modules.auth.dependencies import CurrentUserDep, OptionalUserDep, get_auth_service
from app.modules.auth.exceptions import NotAuthenticated
from app.modules.auth.session import AuthSession
from app.modules.tenant.dependencies import get_dynamic_tenant_service

TENANT = "000007"


def _session(tenant_id: str = TENANT) -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        user_id=7,
        tenant_id=tenant_id,
        username="alice",
        nickname="Alice",
        dept_id=3,
        issued_at=now,
        expires_at=now + timedelta(minutes=30),
        refresh_digest="digest",
    )


class _StubAuthService:
    """只认一个令牌串，别的一律当没登录。"""

    def __init__(self, token: str = "good") -> None:
        self._token = token

    async def resolve(self, token: str) -> AuthSession:
        if token != self._token:
            raise NotAuthenticated("令牌不对")
        return _session()


class _StubDynamicTenantService:
    """没人切过租户，直接返回会话里那家。

    真的那个要读 redis（`tenant/dynamic.py`），多租户开着时每个已登录请求都会读一次。这里
    的用例只验上下文传不传得到，接上真 redis 会让它跟着开关和本机有没有 redis 一起飘。
    """

    async def effective_tenant_id(self, *, user_id: int, session_tenant_id: str) -> str:
        return session_tenant_id


def _scope() -> dict[str, Any]:
    operator = get_current_operator()
    return {
        "tenant_id": get_current_tenant_id(),
        "user_id": operator.user_id if operator else None,
        "dept_id": operator.dept_id if operator else None,
    }


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = FastAPI()

    @app.get("/scope")
    async def read_scope(session: CurrentUserDep) -> dict[str, Any]:
        return _scope()

    @app.get("/maybe")
    async def read_scope_optionally(session: OptionalUserDep) -> dict[str, Any]:
        return _scope()

    app.dependency_overrides[get_auth_service] = _StubAuthService
    app.dependency_overrides[get_dynamic_tenant_service] = _StubDynamicTenantService

    # 上一条用例可能在同一个线程里留下值，先清干净再验。
    set_current_tenant_id(None)
    set_current_operator(None)

    with TestClient(app) as opened:
        yield opened


def test_the_endpoint_sees_the_tenant_of_the_caller(client: TestClient) -> None:
    response = client.get("/scope", headers={"Authorization": "Bearer good"})

    assert response.json() == {"tenant_id": TENANT, "user_id": 7, "dept_id": 3}


def test_an_anonymous_request_leaves_the_scope_empty(client: TestClient) -> None:
    """匿名接口的查询一个租户条件都不带，租户要自己当参数传。"""
    response = client.get("/maybe")

    assert response.json() == {"tenant_id": None, "user_id": None, "dept_id": None}


def test_a_rejected_token_leaves_the_scope_empty(client: TestClient) -> None:
    response = client.get("/maybe", headers={"Authorization": "Bearer forged"})

    assert response.json() == {"tenant_id": None, "user_id": None, "dept_id": None}


def test_the_scope_does_not_leak_into_the_next_request(client: TestClient) -> None:
    """上下文不显式复位，靠的是每个请求跑在自己的 task 上。这条钉住那个前提。"""
    client.get("/scope", headers={"Authorization": "Bearer good"})

    response = client.get("/maybe")

    assert response.json()["tenant_id"] is None

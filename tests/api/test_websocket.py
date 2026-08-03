from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_publisher
from app.api.websocket import router as websocket_router
from app.api.websocket import websocket_endpoint
from app.config import get_settings
from app.core.codes import Code
from app.infra.websocket.constants import INTERNAL_ERROR, POLICY_VIOLATION
from app.modules.auth.api.deps import get_auth_service
from app.modules.auth.exceptions import ClientIdMismatch, NotAuthenticated
from app.modules.auth.session import AuthSession


def _session(client_id: str | None = "web") -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        user_id=42,
        tenant_id="000000",
        username="alice",
        nickname="爱丽丝",
        client_id=client_id,
        issued_at=now,
        expires_at=now + timedelta(minutes=30),
        refresh_digest="refresh",
    )


class _StubAuthService:
    """只实现握手用到的那个用例。

    clientId 该怎么算匹配是 auth 模块的规则，在 tests/modules/auth 里测；这里只管
    "抛出来的异常变成哪一种关闭帧"。
    """

    def __init__(self, result: AuthSession | Exception) -> None:
        self._result = result

    async def resolve_for_connection(
        self, token: str, *, client_id: str | None, require_client_id: bool
    ) -> AuthSession:
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


@pytest.fixture
def app() -> FastAPI:
    # main.py 只在 WEBSOCKET_ENABLED 时挂这个路由，测试里自己搭一个最小 app
    application = FastAPI()
    application.include_router(websocket_router)
    return application


async def _handshake(app: FastAPI, headers: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """直接驱动 ASGI 接口，返回服务端发出的全部消息。

    不走 TestClient：它不会像 uvicorn 那样把「accept 之前的 close」降级成 HTTP 403，
    两种写法在它眼里一模一样，测不出关闭帧到底发没发出去。
    """
    path = get_settings().websocket_path
    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "scheme": "ws",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
        "client": ("127.0.0.1", 51000),
        "server": ("testserver", 80),
        "subprotocols": [],
    }
    sent: list[dict[str, Any]] = []
    incoming = [{"type": "websocket.connect"}]

    async def receive() -> dict[str, Any]:
        return incoming.pop(0) if incoming else {"type": "websocket.disconnect", "code": 1005}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await app(scope, receive, send)

    return sent


async def _close_info(app: FastAPI, headers: dict[str, str] | None = None) -> tuple[int, str]:
    messages = await _handshake(app, headers)
    close = messages[-1]

    assert close["type"] == "websocket.close"

    return close["code"], close["reason"]


async def test_a_rejected_handshake_is_accepted_before_it_is_closed(app: FastAPI) -> None:
    """关闭码要送到前端，就必须先 accept 再 close —— 顺序反了 uvicorn 只回 HTTP 403。"""
    messages = await _handshake(app)

    assert [message["type"] for message in messages] == [
        "websocket.accept",
        "websocket.close",
    ]


async def test_a_missing_token_is_closed_with_a_policy_violation(app: FastAPI) -> None:
    code, reason = await _close_info(app)

    assert code == POLICY_VIOLATION
    assert reason == "WebSocket 认证失败"


async def test_an_invalid_token_is_closed_with_a_policy_violation(app: FastAPI) -> None:
    app.dependency_overrides[get_auth_service] = lambda: _StubAuthService(
        NotAuthenticated("访问令牌不存在或已失效")
    )

    code, reason = await _close_info(app, {"authorization": "Bearer nope"})

    assert code == POLICY_VIOLATION
    assert reason == "WebSocket 认证失败"


async def test_an_unexpected_auth_failure_is_closed_with_an_internal_error(app: FastAPI) -> None:
    app.dependency_overrides[get_auth_service] = lambda: _StubAuthService(
        RuntimeError("redis down")
    )

    code, reason = await _close_info(app, {"authorization": "Bearer any"})

    assert code == INTERNAL_ERROR
    assert reason == "WebSocket 服务异常"


async def test_a_mismatched_client_id_gets_its_own_reason(app: FastAPI) -> None:
    """和"认证失败"分开：前端要据此换 clientid 重连，而不是跳登录页。"""
    app.dependency_overrides[get_auth_service] = lambda: _StubAuthService(
        ClientIdMismatch("clientId 与签发令牌的端不一致")
    )

    code, reason = await _close_info(app, {"authorization": "Bearer ok", "clientid": "app"})

    assert code == POLICY_VIOLATION
    assert reason == "clientId 与登录会话不匹配"


async def test_a_disallowed_origin_is_closed_with_a_policy_violation(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "websocket_allowed_origins", "https://admin.example.com")

    code, reason = await _close_info(app, {"origin": "https://evil.example.com"})

    assert code == POLICY_VIOLATION
    assert reason == "Origin 不在允许列表"


def test_the_publisher_and_manager_can_be_swapped_through_dependency_overrides() -> None:
    """设施走 Depends 而不是直接 import，测试才能换成替身而不去 monkeypatch 模块属性。"""
    published: list[tuple[list[int], object]] = []

    async def recording_publish(user_ids, data: object, *, msg: str = "ok") -> int:
        published.append((list(user_ids), data))
        return 1

    app = FastAPI()
    app.include_router(websocket_router)
    app.dependency_overrides[get_auth_service] = lambda: _StubAuthService(_session())
    app.dependency_overrides[get_publisher] = lambda: recording_publish

    with TestClient(app) as client:
        with client.websocket_connect(
            f"{get_settings().websocket_path}?Authorization=ok&clientid=web"
        ) as websocket:
            assert json.loads(websocket.receive_text())["code"] == Code.CONNECTED
            websocket.send_json({"content": "hello"})
            websocket.send_text("ping")
            assert websocket.receive_text() == "pong"

    assert published == [([42], {"content": "hello"})]


def test_the_endpoint_is_registered_on_the_configured_path() -> None:
    path = get_settings().websocket_path
    routes = [route for route in websocket_router.routes if route.path == path]

    assert len(routes) == 1
    assert routes[0].endpoint is websocket_endpoint

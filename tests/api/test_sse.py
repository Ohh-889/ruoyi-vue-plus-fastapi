from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import ANY

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.exception_handlers import register_exception_handlers
from app.api.sse import router as sse_router
from app.config import get_settings
from app.core.exceptions import register_error_mappings
from app.infra.realtime.constants import CONNECTION_CLOSED, CONNECTION_READY, TOKEN_STALE
from app.modules.auth.dependencies import get_auth_service
from app.modules.auth.exceptions import AUTH_ERROR_MAPPINGS, ClientIdMismatch, NotAuthenticated
from app.modules.auth.session import AuthSession


def _session(
    client_id: str | None = "web", *, ttl: timedelta = timedelta(minutes=30)
) -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        user_id=42,
        tenant_id="000000",
        username="alice",
        nickname="爱丽丝",
        client_id=client_id,
        issued_at=now,
        expires_at=now + ttl,
        refresh_digest="refresh",
    )


def _expiring_session() -> AuthSession:
    """马上就到期的会话。

    事件流不会自己结束，而 TestClient 没法中途丢下一条还在写的响应 —— 读一半退出上下文
    会一直卡到超时。让令牌立刻到期，服务端主动发 close 事件收尾，一次请求就能把整条链路
    从握手走到结束。
    """
    return _session(ttl=timedelta(milliseconds=100))


class _StubAuthService:
    """只实现握手用到的那个用例。"""

    def __init__(self, result: AuthSession | Exception) -> None:
        self._result = result

    async def resolve_for_connection(
        self, token: str, *, client_id: str | None, require_client_id: bool
    ) -> AuthSession:
        if isinstance(self._result, Exception):
            raise self._result
        return self._result

    async def resolve(self, token: str) -> AuthSession:
        return _session()


@pytest.fixture
def sse_path() -> str:
    return get_settings().sse_path


def _app(result: AuthSession | Exception = None) -> FastAPI:  # type: ignore[assignment]
    # main.py 只在 SSE_ENABLED 时挂这个路由，测试里自己搭一个最小 app
    application = FastAPI()
    register_error_mappings(AUTH_ERROR_MAPPINGS)
    register_exception_handlers(application)
    application.include_router(sse_router)
    if result is not None:
        application.dependency_overrides[get_auth_service] = lambda: _StubAuthService(result)
    return application


def test_a_handshake_without_a_token_gets_a_real_401(sse_path: str) -> None:
    """SSE 是普通 HTTP 请求，认证失败直接回状态码和信封。

    WebSocket 那边只能先 accept 再发关闭帧，前端拿不到状态码 —— 这是 SSE 实打实便宜的地方。
    """
    with TestClient(_app()) as client:
        response = client.get(sse_path)

    assert response.status_code == 401
    assert response.json()["code"] == "8888"


def test_an_invalid_token_is_rejected_with_the_same_code_as_any_other_endpoint(
    sse_path: str,
) -> None:
    with TestClient(_app(NotAuthenticated("访问令牌不存在或已失效"))) as client:
        response = client.get(sse_path, params={"Authorization": "nope"})

    assert response.status_code == 401
    assert response.json()["code"] == "8888"


def test_a_mismatched_client_id_is_rejected(sse_path: str) -> None:
    with TestClient(_app(ClientIdMismatch("clientId 与签发令牌的端不一致"))) as client:
        response = client.get(sse_path, params={"Authorization": "ok", "clientid": "app"})

    assert response.status_code == 401


def test_a_disallowed_origin_never_reaches_the_auth_service(
    sse_path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "sse_allowed_origins", "https://admin.example.com")

    with TestClient(_app(_session())) as client:
        response = client.get(sse_path, headers={"origin": "https://evil.example.com"})

    assert response.status_code == 403


def test_an_authenticated_handshake_opens_an_event_stream(sse_path: str) -> None:
    with TestClient(_app(_expiring_session())) as client:
        response = client.get(sse_path, params={"Authorization": "ok", "clientid": "web"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"

    retry, ready = response.text.split("\n\n")[:2]
    assert retry == "retry: 5000"
    assert json.loads(ready.removeprefix("event: ready\ndata: ")) == {
        "type": CONNECTION_READY,
        "request_id": None,
        "code": "0001",
        "msg": "连接成功",
        # 前端同时挂着 WebSocket 和 SSE 时靠 msg_id 去重
        "msg_id": ANY,
        "data": {"connection_id": ANY, "user_id": 42, "transport": "sse"},
    }


def test_an_expired_token_ends_the_stream_with_a_close_event(sse_path: str) -> None:
    """SSE 关不掉客户端，EventSource 断了就自动重连。停不停得由这条事件里的码说了算。"""
    with TestClient(_app(_expiring_session())) as client:
        response = client.get(sse_path, params={"Authorization": "ok", "clientid": "web"})

    frame = response.text.rsplit("event: close\ndata: ", 1)[-1]
    envelope = json.loads(frame.strip())

    assert envelope["type"] == CONNECTION_CLOSED
    assert envelope["data"] == {"code": TOKEN_STALE, "reason": "登录已过期"}


def test_the_stream_carries_no_cors_header(sse_path: str) -> None:
    """建流不自己发 CORS 头。

    前端跨源调这个后端时，需要 CORS 的不只是 SSE —— 每一次 XHR 都要，那时候该装
    CORSMiddleware，只给这一个端点补头是个半拉子。开发环境走 vite 代理、生产环境前后端
    同源或前面有反代，这两种情况都不需要它。
    """
    with TestClient(_app(_expiring_session())) as client:
        response = client.get(
            sse_path,
            headers={"origin": "http://localhost:9528"},
            params={"Authorization": "ok", "clientid": "web"},
        )

    assert "access-control-allow-origin" not in response.headers


def test_a_bearer_header_is_accepted_too(sse_path: str) -> None:
    """EventSource 设不了请求头，但移动端和服务间调用可以，两种写法都得认。"""
    with TestClient(_app(_expiring_session())) as client:
        response = client.get(
            sse_path,
            params={"clientid": "web"},
            headers={"Authorization": "Bearer ok"},
        )

    assert response.status_code == 200
    assert response.text.startswith("retry: 5000")

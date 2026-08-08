from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.api.deps import get_inbound_dispatcher
from app.api.websocket import router, settings
from app.core.codes import Code
from app.infra.realtime import InboundDispatcher, InboundMessage
from app.infra.realtime.constants import MESSAGE_ERROR
from app.infra.websocket.constants import MESSAGE_TOO_BIG, TOKEN_STALE
from app.modules.auth.api.deps import get_auth_service
from app.modules.auth.exceptions import AccessTokenRotated, NotAuthenticated
from app.modules.auth.service import AuthService
from app.modules.auth.session import AuthSession


def session() -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        user_id=7,
        tenant_id="000000",
        username="admin",
        nickname="管理员",
        client_id="client-1",
        issued_at=now,
        expires_at=now + timedelta(minutes=30),
        refresh_digest="refresh",
    )


class FakeAuthService:
    """只替掉令牌查库那一步，clientId 那条规则仍然跑 AuthService 的真实实现。"""

    resolve_for_connection = AuthService.resolve_for_connection

    async def resolve(self, token: str) -> AuthSession:
        if token != "valid-token":
            raise NotAuthenticated("bad token")
        return session()


ECHO_TYPE = "test.echo.send"


def _echo_dispatcher() -> InboundDispatcher:
    """一个把收到的 data 原样回执的处理器。

    这一层测的是传输和协议，不是业务：真实的上行命令由各模块登记，规则在它们自己的测试里。
    """
    dispatcher = InboundDispatcher()

    async def echo(message: InboundMessage) -> None:
        await message.reply(message.data)

    dispatcher.register(ECHO_TYPE, echo)
    return dispatcher


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_auth_service] = FakeAuthService
    app.dependency_overrides[get_inbound_dispatcher] = _echo_dispatcher
    return app


@pytest.fixture
def websocket_client() -> TestClient:
    return TestClient(_app())


CONNECTED_URL = "/resource/websocket?Authorization=valid-token&clientid=client-1"


@contextmanager
def connected(
    client: TestClient, url: str = CONNECTED_URL, **kwargs: object
) -> Iterator[WebSocketTestSession]:
    """连上并消费掉服务端主动发的 ready 消息，之后才是这个用例关心的往来。"""
    with client.websocket_connect(url, **kwargs) as websocket:  # type: ignore[arg-type]
        assert json.loads(websocket.receive_text())["code"] == Code.CONNECTED

        yield websocket


def envelope(payload: str | dict[str, object]) -> dict[str, object]:
    """信封剩下的内容，顺带确认 msg_id 在。

    msg_id 每条消息都不一样，断言里写不出固定值，但它必须存在 —— 前端靠它在同时挂着
    WebSocket 和 SSE 时去重。
    """
    body = json.loads(payload) if isinstance(payload, str) else dict(payload)

    assert body.pop("msg_id")

    return body


def test_the_server_announces_readiness_before_anything_else(
    websocket_client: TestClient,
) -> None:
    """前端要等这条才算连上。

    onopen 不够用：握手失败也得先 accept 才发得出关闭码，那种情况下 onopen 照样触发，
    之后才 onclose —— 只认 onopen 的前端会在认证失败时把连接状态点亮、把重连退避清零。
    """
    with websocket_client.websocket_connect(CONNECTED_URL) as websocket:
        announcement = json.loads(websocket.receive_text())

    assert announcement["code"] == Code.CONNECTED
    assert announcement["msg"] == "连接成功"
    assert announcement["data"]["user_id"] == 7
    assert announcement["data"]["transport"] == "websocket"
    # 排查用：用户报"收不到消息"时拿这个 id 去日志里捞这条连接的完整生命周期
    assert announcement["data"]["connection_id"]


def test_authenticated_connection_supports_heartbeat(
    websocket_client: TestClient,
) -> None:
    with connected(websocket_client) as websocket:
        websocket.send_text("ping")

        assert websocket.receive_text() == "pong"


def test_a_command_gets_a_result_carrying_its_request_id(
    websocket_client: TestClient,
) -> None:
    """回执的 type 是命令的 type 加 ".result"，由传输层统一拼，处理器不用各自声明。"""
    with connected(websocket_client) as websocket:
        websocket.send_json({"id": "c_1", "type": ECHO_TYPE, "data": {"content": "hello"}})

        assert envelope(websocket.receive_json()) == {
            "type": f"{ECHO_TYPE}.result",
            "request_id": "c_1",
            "code": "0000",
            "msg": "ok",
            "data": {"content": "hello"},
        }


def test_a_command_without_an_id_still_gets_its_result(
    websocket_client: TestClient,
) -> None:
    """id 是给并发客户端对回执用的，不发也能用，只是对不上号。"""
    with connected(websocket_client) as websocket:
        websocket.send_json({"type": ECHO_TYPE, "data": {"content": "hello"}})

        assert envelope(websocket.receive_json())["request_id"] is None


@pytest.mark.parametrize(
    "frame",
    [
        pytest.param("hello", id="不是 JSON"),
        pytest.param("[1, 2, 3]", id="JSON 但不是对象"),
        pytest.param('{"data": {"content": "hello"}}', id="没有 type"),
    ],
)
def test_a_frame_that_is_not_a_typed_envelope_returns_an_error(
    websocket_client: TestClient, frame: str
) -> None:
    """回归：没有 type 的对象以前会被原样投给该用户的全部在线连接，包括他的 SSE 连接。"""
    with connected(websocket_client) as websocket:
        websocket.send_text(frame)

        assert envelope(websocket.receive_text()) == {
            "type": MESSAGE_ERROR,
            "request_id": None,
            "code": "400",
            "msg": "WebSocket 消息必须是带 type 的 JSON 对象",
            "data": None,
        }


def test_an_unclaimed_type_is_rejected_without_closing_the_connection(
    websocket_client: TestClient,
) -> None:
    with connected(websocket_client) as websocket:
        websocket.send_json({"id": "c_2", "type": "nobody.claims.this", "data": {}})

        assert envelope(websocket.receive_json()) == {
            "type": MESSAGE_ERROR,
            "request_id": "c_2",
            "code": "400",
            "msg": "不支持的消息类型",
            "data": None,
        }

        websocket.send_text("ping")

        assert websocket.receive_text() == "pong"


def test_an_oversized_message_is_rejected_without_logging_its_body(
    websocket_client: TestClient,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "websocket_max_message_size", 16)
    secret = "x" * 64

    with caplog.at_level(logging.DEBUG, logger="app.infra.websocket.handler"):
        with connected(websocket_client) as websocket:
            websocket.send_text(secret)
            with pytest.raises(WebSocketDisconnect) as closed:
                websocket.receive_text()

    assert closed.value.code == MESSAGE_TOO_BIG
    assert closed.value.reason == "消息超过大小限制"
    assert secret not in caplog.text


def test_bearer_authorization_header_is_supported(websocket_client: TestClient) -> None:
    with connected(
        websocket_client,
        "/resource/websocket?clientid=client-1",
        headers={"Authorization": "Bearer valid-token"},
    ) as websocket:
        websocket.send_text("ping")
        assert websocket.receive_text() == "pong"


def test_binary_message_is_ignored_without_closing_connection(
    websocket_client: TestClient,
) -> None:
    with connected(websocket_client) as websocket:
        websocket.send_bytes(b"binary")
        websocket.send_text("ping")
        assert websocket.receive_text() == "pong"


def test_revoked_session_is_closed_during_periodic_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RevokedAfterHandshake:
        resolve_for_connection = AuthService.resolve_for_connection

        def __init__(self) -> None:
            self.calls = 0

        async def resolve(self, token: str) -> AuthSession:
            self.calls += 1
            if self.calls > 1:
                raise NotAuthenticated("logged out")
            return session()

    service = RevokedAfterHandshake()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_auth_service] = lambda: service
    app.dependency_overrides[get_inbound_dispatcher] = _echo_dispatcher
    monkeypatch.setattr(settings, "websocket_auth_check_interval_seconds", 0.01)

    with TestClient(app) as client:
        with connected(client) as websocket:
            with pytest.raises(WebSocketDisconnect) as closed:
                websocket.receive_text()

    assert service.calls == 2
    assert closed.value.code == 1008
    assert closed.value.reason == "登录状态已失效"


def test_a_rotated_token_closes_with_its_own_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """续签换掉令牌和登出必须给不同的关闭码：前者前端要拿新令牌重连，后者要停下。"""

    class RotatedAfterHandshake:
        resolve_for_connection = AuthService.resolve_for_connection

        def __init__(self) -> None:
            self.calls = 0

        async def resolve(self, token: str) -> AuthSession:
            self.calls += 1
            if self.calls > 1:
                raise AccessTokenRotated("续签换掉了")
            return session()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_auth_service] = RotatedAfterHandshake
    app.dependency_overrides[get_inbound_dispatcher] = _echo_dispatcher
    monkeypatch.setattr(settings, "websocket_auth_check_interval_seconds", 0.01)

    with TestClient(app) as client:
        with connected(client) as websocket:
            with pytest.raises(WebSocketDisconnect) as closed:
                websocket.receive_text()

    assert closed.value.code == TOKEN_STALE
    assert closed.value.reason == "令牌已轮换"


def test_an_expired_token_closes_with_the_reconnectable_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """令牌自己走到过期不用等复核，精确掐点关闭，而且同样是"可以重连"那一类。"""

    class ExpiringSoon:
        resolve_for_connection = AuthService.resolve_for_connection

        async def resolve(self, token: str) -> AuthSession:
            expiring = session()
            return expiring.model_copy(
                update={"expires_at": datetime.now(UTC) + timedelta(milliseconds=50)}
            )

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_auth_service] = ExpiringSoon
    app.dependency_overrides[get_inbound_dispatcher] = _echo_dispatcher
    monkeypatch.setattr(settings, "websocket_auth_check_interval_seconds", 60.0)

    with TestClient(app) as client:
        with connected(client) as websocket:
            with pytest.raises(WebSocketDisconnect) as closed:
                websocket.receive_text()

    assert closed.value.code == TOKEN_STALE
    assert closed.value.reason == "登录已过期"


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("/resource/websocket?Authorization=bad-token&clientid=client-1", "WebSocket 认证失败"),
        (
            "/resource/websocket?Authorization=valid-token&clientid=wrong-client",
            "clientId 与登录会话不匹配",
        ),
    ],
)
def test_invalid_token_or_client_id_is_rejected(
    websocket_client: TestClient, url: str, reason: str
) -> None:
    # 握手先成功、随后收到 1008 —— 拒绝的原因要靠关闭帧带给前端，见 api/websocket.py 的 _reject
    with websocket_client.websocket_connect(url) as websocket:
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_text()

    assert closed.value.code == 1008
    assert closed.value.reason == reason

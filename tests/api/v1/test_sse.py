from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.api.v1.endpoints import sse as sse_endpoint
from app.main import app
from app.modules.auth.dependencies import get_current_session
from app.modules.auth.session import AuthSession


def _session() -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        user_id=42,
        tenant_id="000000",
        username="alice",
        nickname="爱丽丝",
        issued_at=now,
        expires_at=now + timedelta(minutes=30),
        refresh_digest="refresh",
    )


def test_push_requires_login(client: TestClient, v1_prefix: str) -> None:
    response = client.post(
        f"{v1_prefix}/sse/push",
        json={"content": "测试消息"},
    )

    assert response.status_code == 401


def test_push_is_refused_when_sse_is_off(client: TestClient, v1_prefix: str, monkeypatch) -> None:
    """只开了 WebSocket 的部署上，SSE 联调页该拿到明确的 503 而不是一条发不出去的消息。"""
    app.dependency_overrides[get_current_session] = _session
    monkeypatch.setattr(sse_endpoint.get_settings(), "sse_enabled", False)
    try:
        response = client.post(f"{v1_prefix}/sse/push", json={"content": "测试消息"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503


def test_the_text_stream_sends_one_delta_per_character_then_done(
    client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = _session
    try:
        response = client.post(
            f"{v1_prefix}/sse/stream",
            json={"text": "你好", "delay_ms": 0},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    frames = [frame for frame in response.text.split("\n\n") if frame]
    assert [json.loads(f.removeprefix("event: delta\ndata: "))["text"] for f in frames[:2]] == [
        "你",
        "好",
    ]
    assert json.loads(frames[-1].removeprefix("event: done\ndata: ")) == {"chunks": 2}


def test_the_text_stream_does_not_depend_on_the_notification_channel(
    client: TestClient, v1_prefix: str, monkeypatch
) -> None:
    """SSE_ENABLED 管的是 /resource/sse 那条常驻通知连接，和这条请求作用域的流没关系。"""
    app.dependency_overrides[get_current_session] = _session
    monkeypatch.setattr(sse_endpoint.get_settings(), "sse_enabled", False)
    try:
        response = client.post(
            f"{v1_prefix}/sse/stream",
            json={"text": "在", "delay_ms": 0},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200


def test_the_text_stream_requires_login(client: TestClient, v1_prefix: str) -> None:
    response = client.post(f"{v1_prefix}/sse/stream", json={"text": "在"})

    assert response.status_code == 401


def test_push_publishes_to_the_current_user(
    client: TestClient,
    v1_prefix: str,
    monkeypatch,
) -> None:
    published: list[tuple[int, object, str]] = []

    async def fake_send(user_id: int, data: object, *, message_type: str, msg: str = "ok") -> int:
        published.append((user_id, data, msg))
        return 2

    app.dependency_overrides[get_current_session] = _session
    monkeypatch.setattr(sse_endpoint, "send_to_user", fake_send)
    monkeypatch.setattr(sse_endpoint.get_settings(), "sse_enabled", True)
    try:
        response = client.post(
            f"{v1_prefix}/sse/push",
            json={
                "content": "订单已支付",
                "title": "订单通知",
                "type": "success",
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "code": "0000",
        "msg": "消息已发布",
        "data": {"local_connections": 2},
    }
    assert published == [
        (
            42,
            {
                "title": "订单通知",
                "content": "订单已支付",
                "type": "success",
            },
            "消息已发布",
        )
    ]

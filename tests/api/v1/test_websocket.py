from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.api.v1.endpoints import websocket as websocket_endpoint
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
        f"{v1_prefix}/websocket/push",
        json={"content": "测试消息"},
    )

    assert response.status_code == 401


def test_push_publishes_to_the_current_user(
    client: TestClient,
    v1_prefix: str,
    monkeypatch,
) -> None:
    published: list[tuple[list[int], object, str]] = []

    async def fake_publish(user_ids, data: object, *, msg: str = "ok") -> int:
        published.append((list(user_ids), data, msg))
        return 2

    app.dependency_overrides[get_current_session] = _session
    monkeypatch.setattr(websocket_endpoint, "publish_message", fake_publish)
    monkeypatch.setattr(websocket_endpoint.get_settings(), "websocket_enabled", True)
    try:
        response = client.post(
            f"{v1_prefix}/websocket/push",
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
            [42],
            {
                "title": "订单通知",
                "content": "订单已支付",
                "type": "success",
            },
            "消息已发布",
        )
    ]

"""请求 id 中间件。

它和异常处理器分两处给响应加同一个头（未处理异常那条响应走不到中间件），所以要盯着
两条路径都带上、且没有带重复。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.exception_handlers import register_exception_handlers
from app.api.middleware import RequestIdMiddleware
from app.config import get_settings
from app.core.requestid import REQUEST_ID_HEADER, get_request_id

INBOUND = "abc-123_XYZ.0"


@pytest.fixture
def app() -> FastAPI:
    application = FastAPI()
    register_exception_handlers(application)
    application.add_middleware(RequestIdMiddleware)

    @application.get("/ok")
    async def ok() -> dict[str, str | None]:
        return {"seen": get_request_id()}

    @application.get("/boom")
    async def boom() -> dict[str, str]:
        raise ValueError("炸了")

    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


@pytest.fixture
def trusting_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "trust_proxy", True)


async def test_every_response_carries_a_request_id(client: AsyncClient) -> None:
    response = await client.get("/ok")

    assert response.headers[REQUEST_ID_HEADER]


async def test_the_endpoint_sees_the_same_id_that_the_caller_gets_back(
    client: AsyncClient,
) -> None:
    """两边对不上的话，用户贴过来的那个头在日志里根本搜不到。"""
    response = await client.get("/ok")

    assert response.json()["seen"] == response.headers[REQUEST_ID_HEADER]


async def test_two_requests_get_different_ids(client: AsyncClient) -> None:
    first = await client.get("/ok")
    second = await client.get("/ok")

    assert first.headers[REQUEST_ID_HEADER] != second.headers[REQUEST_ID_HEADER]


async def test_a_forged_inbound_header_is_ignored_by_default(client: AsyncClient) -> None:
    response = await client.get("/ok", headers={REQUEST_ID_HEADER: INBOUND})

    assert response.headers[REQUEST_ID_HEADER] != INBOUND


async def test_an_inbound_header_is_reused_once_the_proxy_is_trusted(
    client: AsyncClient, trusting_proxy: None
) -> None:
    """网关已经发过 id 时要沿用它，不然两边的日志串不到一起。"""
    response = await client.get("/ok", headers={REQUEST_ID_HEADER: INBOUND})

    assert response.headers[REQUEST_ID_HEADER] == INBOUND


async def test_an_unhandled_error_still_carries_the_request_id(client: AsyncClient) -> None:
    """这条响应绕开了中间件，由异常处理器自己加，而它恰好是最需要拿去翻日志的一次。"""
    response = await client.get("/boom")

    assert response.status_code == 500
    assert response.headers[REQUEST_ID_HEADER]


async def test_the_request_id_is_not_sent_twice(client: AsyncClient) -> None:
    """异常处理器和中间件都想加这个头，重复下发会让网关和客户端各取一个。"""
    response = await client.get("/boom")

    assert len(response.headers.get_list(REQUEST_ID_HEADER)) == 1


async def test_the_logged_id_matches_the_one_returned(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    """整套东西的意义就在这一条：拿着响应头能在日志里定位到那次请求。

    structlog 交给标准库的那条记录，msg 就是处理完的事件字典，字段可以直接断言。
    """
    with caplog.at_level(logging.ERROR, logger="app.api.exception_handlers"):
        response = await client.get("/boom")

    (record,) = caplog.records
    assert record.msg["request_id"] == response.headers[REQUEST_ID_HEADER]


async def test_the_log_event_keeps_the_route_as_fields(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    """method / path 是字段而不是拼进句子的文本，日志系统里才按得动。"""
    with caplog.at_level(logging.ERROR, logger="app.api.exception_handlers"):
        await client.get("/boom")

    (record,) = caplog.records
    assert record.msg["event"] == "未处理异常"
    assert record.msg["method"] == "GET"
    assert record.msg["path"] == "/boom"

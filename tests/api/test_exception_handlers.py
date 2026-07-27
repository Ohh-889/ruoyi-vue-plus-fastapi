import logging
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.exceptions import (
    ConnectionError as RedisConnectionError,
)
from redis.exceptions import (
    LockNotOwnedError,
    ResponseError,
)

from app.api.exception_handlers import register_exception_handlers

# 真实的 redis 报错长这样，带内网地址和端口
CONNECTION_ERROR_DETAIL = "Error connecting to redis-master.internal:6379."


@pytest.fixture
def app() -> FastAPI:
    application = FastAPI()
    register_exception_handlers(application)

    @application.get("/lock")
    async def lock() -> dict[str, str]:
        raise LockNotOwnedError("锁已被别人持有")

    @application.get("/down")
    async def down() -> dict[str, str]:
        raise RedisConnectionError(CONNECTION_ERROR_DETAIL)

    @application.get("/wrong-type")
    async def wrong_type() -> dict[str, str]:
        raise ResponseError("WRONGTYPE Operation against a key holding the wrong kind of value")

    @application.get("/unmapped")
    async def unmapped() -> dict[str, str]:
        raise ValueError("跟 redis 无关")

    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


async def test_lock_failure_returns_503(client: AsyncClient) -> None:
    response = await client.get("/lock")

    assert response.status_code == 503
    assert response.json() == {"detail": "业务处理中，请稍后再试"}


async def test_connection_failure_returns_503(client: AsyncClient) -> None:
    response = await client.get("/down")

    assert response.status_code == 503
    assert response.json() == {"detail": "服务暂时不可用，请稍后再试"}


async def test_response_error_returns_500(client: AsyncClient) -> None:
    """WRONGTYPE 这类是代码写错了，重试没用，不该是 503。"""
    response = await client.get("/wrong-type")

    assert response.status_code == 500
    assert response.json() == {"detail": "服务内部错误"}


async def test_retryable_failures_send_retry_after(client: AsyncClient) -> None:
    assert (await client.get("/lock")).headers["retry-after"] == "1"
    assert (await client.get("/down")).headers["retry-after"] == "5"


async def test_non_retryable_failure_sends_no_retry_after(client: AsyncClient) -> None:
    assert "retry-after" not in (await client.get("/wrong-type")).headers


async def test_response_never_leaks_the_internal_address(client: AsyncClient) -> None:
    response = await client.get("/down")

    assert "redis-master.internal" not in response.text
    assert "6379" not in response.text


async def test_full_exception_still_reaches_the_log(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    """对外脱敏，但排查要用的信息一点不能少。"""
    with caplog.at_level(logging.ERROR, logger="app.api.exception_handlers"):
        await client.get("/down")

    (record,) = caplog.records
    assert record.exc_info is not None  # 带堆栈
    assert CONNECTION_ERROR_DETAIL in caplog.text


async def test_unmapped_exception_is_not_swallowed(client: AsyncClient) -> None:
    """没登记的异常必须继续往上抛，不能被兜底成一个假的 5xx。"""
    with pytest.raises(ValueError, match="跟 redis 无关"):
        await client.get("/unmapped")

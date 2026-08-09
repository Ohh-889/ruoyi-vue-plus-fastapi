import logging
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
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


class Credentials(BaseModel):
    username: str
    age: int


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

    @application.get("/cooling-down")
    async def cooling_down() -> dict[str, str]:
        # 冷却和限流的等待时间按每次请求算，映射表里那个固定值填不出来
        exc = LockNotOwnedError("还要等一会儿")
        exc.retry_after_seconds = 30  # type: ignore[attr-defined]
        raise exc

    @application.get("/unmapped")
    async def unmapped() -> dict[str, str]:
        raise ValueError("跟 redis 无关")

    @application.get("/forbidden")
    async def forbidden() -> dict[str, str]:
        raise HTTPException(status_code=403, detail="无权限")

    @application.post("/login")
    async def login(body: Credentials) -> dict[str, str]:
        return {"username": body.username}

    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


@pytest.fixture
async def lenient_client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """看未处理异常那条响应用。

    默认的 transport 会把 starlette 重新抛出来的异常继续抛给调用方，拿不到已经发出去的
    响应。真实部署里抛出去的那一下是给 uvicorn 和 APM 的，客户端收到的是响应。
    """
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


async def test_lock_failure_returns_503(client: AsyncClient) -> None:
    response = await client.get("/lock")

    assert response.status_code == 503
    assert response.json() == {"code": "503", "msg": "业务处理中，请稍后再试", "data": None}


async def test_connection_failure_returns_503(client: AsyncClient) -> None:
    response = await client.get("/down")

    assert response.status_code == 503
    assert response.json() == {"code": "503", "msg": "服务暂时不可用，请稍后再试", "data": None}


async def test_response_error_returns_500(client: AsyncClient) -> None:
    """WRONGTYPE 这类是代码写错了，重试没用，不该是 503。"""
    response = await client.get("/wrong-type")

    assert response.status_code == 500
    assert response.json() == {"code": "500", "msg": "服务内部错误", "data": None}


async def test_retryable_failures_send_retry_after(client: AsyncClient) -> None:
    assert (await client.get("/lock")).headers["retry-after"] == "1"
    assert (await client.get("/down")).headers["retry-after"] == "5"


async def test_non_retryable_failure_sends_no_retry_after(client: AsyncClient) -> None:
    assert "retry-after" not in (await client.get("/wrong-type")).headers


async def test_an_exception_can_compute_its_own_retry_after(client: AsyncClient) -> None:
    """回归：算好的秒数挂在异常实例上就该盖掉映射表里那个固定值（这里是 1）。"""
    response = await client.get("/cooling-down")

    assert response.headers["retry-after"] == "30"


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


async def test_unmapped_exception_still_returns_the_envelope(lenient_client: AsyncClient) -> None:
    """服务崩了也要给前端认得出的形状，否则拦截器解析不出 code，用户看到的是"网络异常"。"""
    response = await lenient_client.get("/unmapped")

    assert response.status_code == 500
    assert response.json() == {"code": "500", "msg": "服务内部错误", "data": None}


async def test_unmapped_exception_is_still_raised_after_responding(client: AsyncClient) -> None:
    """套了信封不等于把 bug 吞了：starlette 发完响应仍然重新抛，uvicorn 和 APM 照常收得到。"""
    with pytest.raises(ValueError, match="跟 redis 无关"):
        await client.get("/unmapped")


async def test_unmapped_exception_never_leaks_its_own_message(
    lenient_client: AsyncClient,
) -> None:
    response = await lenient_client.get("/unmapped")

    assert "跟 redis 无关" not in response.text


async def test_unmapped_exception_reaches_the_log_with_a_stack(
    lenient_client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="app.api.exception_handlers"):
        await lenient_client.get("/unmapped")

    (record,) = caplog.records
    assert record.exc_info is not None
    assert "跟 redis 无关" in caplog.text


# ---- 框架自带的两类响应也要套信封 ----


async def test_http_exception_is_wrapped_in_the_envelope(client: AsyncClient) -> None:
    response = await client.get("/forbidden")

    assert response.status_code == 403
    assert response.json() == {"code": "403", "msg": "无权限", "data": None}


async def test_an_unknown_route_is_wrapped_in_the_envelope(client: AsyncClient) -> None:
    """URL 拼错是最常走的一条错误路径，它也必须返回前端认识的形状。"""
    response = await client.get("/nope")

    assert response.status_code == 404
    assert response.json()["code"] == "404"
    assert "detail" not in response.json()


async def test_validation_error_returns_the_envelope_with_field_details(
    client: AsyncClient,
) -> None:
    response = await client.post("/login", json={"username": "amy", "age": "老"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "422"
    assert body["msg"] == "参数校验失败"
    assert body["data"][0]["field"] == "body.age"


async def test_validation_error_never_echoes_the_submitted_value(client: AsyncClient) -> None:
    """pydantic 的原始错误带 input 字段，会把用户提交的密码原样回显给客户端和前端日志。"""
    response = await client.post("/login", json={"username": "amy", "password": "hunter2"})

    assert response.status_code == 422
    assert "hunter2" not in response.text

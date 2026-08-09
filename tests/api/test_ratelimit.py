"""限流依赖的接口层行为：拦下时的状态码、信封、Retry-After，以及按什么维度分桶。

跑在 fakeredis 上不用替身：计数和过期正是限流本身，换成内存字典等于把要测的东西测掉了。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from fakeredis import FakeServer
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.exception_handlers import register_exception_handlers
from app.api.ratelimit import RATE_LIMIT_ERROR_MAPPINGS, rate_limit
from app.config import get_settings
from app.core.exceptions import register_error_mappings
from app.infra.redis import get_redis_client
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

WINDOW = timedelta(minutes=1)
LIMIT = 2


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    client = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def app(redis: FakePrefixedRedis) -> FastAPI:
    register_error_mappings(RATE_LIMIT_ERROR_MAPPINGS)
    application = FastAPI()
    register_exception_handlers(application)

    @application.post(
        "/login",
        dependencies=[Depends(rate_limit("login_ip", limit=LIMIT, window=WINDOW))],
    )
    async def login() -> dict[str, str]:
        return {"token": "t-1"}

    @application.post(
        "/register",
        dependencies=[Depends(rate_limit("register_ip", limit=LIMIT, window=WINDOW))],
    )
    async def register() -> dict[str, str]:
        return {"id": "1"}

    application.dependency_overrides[get_redis_client] = lambda: redis
    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, client=("10.0.0.1", 1234))
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


@pytest.fixture
async def another_client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """同一个 app，另一个 IP 打进来。"""
    transport = ASGITransport(app=app, client=("10.0.0.2", 1234))
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


@pytest.fixture
def rate_limit_off(monkeypatch: pytest.MonkeyPatch) -> None:
    # 改缓存里那一个实例，不用 setenv + cache_clear：换掉实例之后，模块级持有 settings 的
    # 那几个文件（api/websocket.py、api/sse.py）读到的还是旧对象，改了等于没改。
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", False)


async def test_requests_within_the_limit_go_through(client: AsyncClient) -> None:
    for _ in range(LIMIT):
        assert (await client.post("/login")).status_code == 200


async def test_the_request_over_the_limit_gets_429(client: AsyncClient) -> None:
    for _ in range(LIMIT):
        await client.post("/login")

    response = await client.post("/login")

    assert response.status_code == 429


async def test_the_rejection_uses_the_normal_envelope(client: AsyncClient) -> None:
    for _ in range(LIMIT + 1):
        response = await client.post("/login")

    assert response.json() == {"code": "429", "msg": "请求过于频繁，请稍后再试", "data": None}


async def test_the_rejection_carries_retry_after(client: AsyncClient) -> None:
    """前端要拿它做倒计时按钮，不下发的话只能自己猜一个数。"""
    for _ in range(LIMIT + 1):
        response = await client.post("/login")

    assert 0 < int(response.headers["retry-after"]) <= 60


async def test_the_rejection_does_not_disclose_the_threshold(client: AsyncClient) -> None:
    """限了多少次、还剩几次是给攻击者标定阈值用的，真人只需要知道等一会儿再来。"""
    for _ in range(LIMIT + 1):
        response = await client.post("/login")

    assert "login_ip" not in response.text
    assert str(LIMIT) not in response.json()["msg"]


async def test_each_endpoint_has_its_own_budget(client: AsyncClient) -> None:
    for _ in range(LIMIT + 1):
        await client.post("/login")

    assert (await client.post("/register")).status_code == 200


async def test_each_ip_has_its_own_budget(client: AsyncClient, another_client: AsyncClient) -> None:
    for _ in range(LIMIT + 1):
        await client.post("/login")

    assert (await another_client.post("/login")).status_code == 200


async def test_nothing_is_counted_while_the_switch_is_off(
    client: AsyncClient, rate_limit_off: None, redis: FakePrefixedRedis
) -> None:
    """关掉之后连计数都不做，压测时不该在 redis 上留一地计数器。"""
    for _ in range(LIMIT + 5):
        assert (await client.post("/login")).status_code == 200

    assert await redis.get("global:rate:login_ip:10.0.0.1") is None

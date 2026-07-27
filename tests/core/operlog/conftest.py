from collections.abc import AsyncIterator, Iterator, Sequence

import pytest
from fastapi import APIRouter, FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.exception_handlers import register_exception_handlers
from app.core.operlog import (
    BusinessType,
    OperLogEvent,
    OperLogRecorder,
    OperLogRoute,
    oper_log,
    set_recorder,
)


class CollectingSink:
    """把事件收在内存里，测试直接断言。"""

    def __init__(self) -> None:
        self.events: list[OperLogEvent] = []

    async def write(self, events: Sequence[OperLogEvent]) -> None:
        self.events.extend(events)


class ExplodingSink:
    """每次写入都失败，用来验证消费协程不会被 sink 带走。"""

    def __init__(self) -> None:
        self.calls = 0

    async def write(self, events: Sequence[OperLogEvent]) -> None:
        self.calls += 1
        raise RuntimeError("sink 挂了")


@pytest.fixture
def sink() -> CollectingSink:
    return CollectingSink()


@pytest.fixture
def recorder(sink: CollectingSink) -> Iterator[OperLogRecorder]:
    instance = OperLogRecorder(sink)
    set_recorder(instance)
    yield instance
    set_recorder(None)


def build_app() -> FastAPI:
    router = APIRouter(route_class=OperLogRoute)

    @router.post("/users")
    @oper_log("用户管理", business_type=BusinessType.INSERT, exclude_params=["nickname"])
    async def create_user(payload: dict) -> dict:
        return {"id": 1, "username": payload.get("username")}

    @router.post("/quiet")
    @oper_log("用户管理", business_type=BusinessType.EXPORT, save_response=False)
    async def quiet(payload: dict) -> dict:
        return {"rows": [1, 2, 3]}

    @router.post("/no-request-body")
    @oper_log("用户管理", save_request=False)
    async def no_request_body(payload: dict) -> dict:
        return {"ok": True}

    @router.post("/boom")
    @oper_log("用户管理", business_type=BusinessType.DELETE)
    async def boom() -> dict:
        raise ValueError("炸了")

    @router.post("/denied")
    @oper_log("用户管理", business_type=BusinessType.GRANT)
    async def denied() -> dict:
        raise HTTPException(status_code=403, detail="没有权限")

    @router.post("/redis-down")
    @oper_log("用户管理", business_type=BusinessType.UPDATE)
    async def redis_down() -> dict:
        raise RedisConnectionError("Error connecting to redis-master.internal:6379.")

    @router.post("/upload")
    @oper_log("用户管理", business_type=BusinessType.IMPORT)
    async def upload() -> dict:
        return {"ok": True}

    @router.get("/plain")
    async def plain() -> dict:
        return {"ok": True}

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(router)
    return app


@pytest.fixture
def app() -> FastAPI:
    return build_app()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client

"""全局中间件。

请求 id 那部分：它和异常处理器分两处给响应加同一个头（未处理异常那条响应走不到中间件），
所以要盯着两条路径都带上、且没有带重复。

访问日志那部分：它是纯 ASGI 的，状态码从 `http.response.start` 消息上截，而未处理异常
根本走不到那条消息 —— 那两条路径都要验。

请求体上限那部分：拒绝要真的以 413 加统一信封回到调用方。FastAPI 解析请求体那一段会把
除 HTTPException 外的异常一律转成 400，所以"拒掉了"和"拒对了"是两件事，都要断言。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import pytest
from fastapi import FastAPI, File, UploadFile
from httpx import ASGITransport, AsyncClient
from starlette.responses import StreamingResponse

from app.api.exception_handlers import register_exception_handlers
from app.api.middleware import (
    AccessLogMiddleware,
    BodySizeLimitMiddleware,
    RequestIdMiddleware,
)
from app.bootstrap import create_app
from app.config import get_settings
from app.core.redact import MASK
from app.core.requestid import REQUEST_ID_HEADER, get_request_id

INBOUND = "abc-123_XYZ.0"

ACCESS_LOGGER = "app.api.middleware.access_log"

# 慢请求那两条测试的阈值和实际耗时。差着一个数量级，机器再抖也不会翻转结论。
SLOW_MS = 10
SLOW_SECONDS = 0.1


def make_app(slow_ms: int = 1000) -> FastAPI:
    application = FastAPI()
    register_exception_handlers(application)
    application.add_middleware(AccessLogMiddleware, slow_ms=slow_ms)
    application.add_middleware(RequestIdMiddleware)

    @application.get("/ok")
    async def ok() -> dict[str, str | None]:
        return {"seen": get_request_id()}

    @application.get("/boom")
    async def boom() -> dict[str, str]:
        raise ValueError("炸了")

    @application.get("/slow")
    async def slow() -> dict[str, bool]:
        await asyncio.sleep(SLOW_SECONDS)
        return {"done": True}

    @application.get("/stream")
    async def stream() -> StreamingResponse:
        async def events() -> AsyncIterator[bytes]:
            # SSE 连接本来就活很久，这里用一次等待把那个特征还原出来
            await asyncio.sleep(SLOW_SECONDS)
            yield b"data: hi\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    return application


@asynccontextmanager
async def client_for(app: FastAPI) -> AsyncGenerator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


@pytest.fixture
def app() -> FastAPI:
    return make_app()


@pytest.fixture
def access_logs(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER)
    return caplog


def access_records(caplog: pytest.LogCaptureFixture) -> list[dict]:
    """访问日志那几条。structlog 交给标准库的记录，msg 就是处理完的事件字典。"""
    return [item.msg for item in caplog.records if item.name == ACCESS_LOGGER]


def access_record(caplog: pytest.LogCaptureFixture, event: str = "请求完成") -> dict:
    (record,) = [item for item in access_records(caplog) if item["event"] == event]
    return record


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with client_for(app) as async_client:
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


async def test_every_request_leaves_a_start_and_a_completion_line(
    client: AsyncClient, access_logs: pytest.LogCaptureFixture
) -> None:
    await client.get("/ok")

    assert [item["event"] for item in access_records(access_logs)] == ["请求开始", "请求完成"]


async def test_the_completion_line_carries_the_route_and_the_outcome(
    client: AsyncClient, access_logs: pytest.LogCaptureFixture
) -> None:
    await client.get("/ok")

    event = access_record(access_logs)
    assert event["method"] == "GET"
    assert event["path"] == "/ok"
    assert event["status_code"] == 200
    assert "duration_ms" in event


async def test_the_start_line_is_written_before_the_endpoint_runs(
    access_logs: pytest.LogCaptureFixture,
) -> None:
    """端点卡住不返回时完成那行永远不会出现，只有开始那行能证明请求到过服务端。

    所以断言的是"端点还没跑完就已经有这行"，不是"最后能数出两行"。
    """
    started = asyncio.Event()

    app = make_app()

    @app.get("/hang")
    async def hang() -> dict[str, bool]:
        started.set()
        await asyncio.sleep(SLOW_SECONDS)
        return {"done": True}

    async with client_for(app) as hang_client:
        request = asyncio.create_task(hang_client.get("/hang"))
        await started.wait()

        assert [item["event"] for item in access_records(access_logs)] == ["请求开始"]

        await request


async def test_the_two_lines_share_one_request_id(
    client: AsyncClient, access_logs: pytest.LogCaptureFixture
) -> None:
    """配对全靠这个字段，对不上的话两行就是两条互不相干的记录。"""
    await client.get("/ok")

    ids = {item["request_id"] for item in access_records(access_logs)}
    assert len(ids) == 1


async def test_both_lines_are_timestamped(
    client: AsyncClient, access_logs: pytest.LogCaptureFixture
) -> None:
    """开始那行的时间就是请求到达的时刻，按时间捞请求靠的是它。"""
    await client.get("/ok")

    assert all(item["timestamp"] for item in access_records(access_logs))


async def test_the_completion_line_carries_the_request_id(
    client: AsyncClient, access_logs: pytest.LogCaptureFixture
) -> None:
    """访问日志要能和该请求的其余日志串起来，串不上就只是一堆孤立的行。"""
    response = await client.get("/ok")

    assert access_record(access_logs)["request_id"] == response.headers[REQUEST_ID_HEADER]


async def test_a_mapped_error_is_logged_with_its_real_status_code(
    client: AsyncClient, access_logs: pytest.LogCaptureFixture
) -> None:
    await client.get("/nope")

    event = access_record(access_logs)
    assert event["status_code"] == 404
    assert event["level"] == "info"


async def test_an_unhandled_error_is_logged_as_a_500(
    client: AsyncClient, access_logs: pytest.LogCaptureFixture
) -> None:
    """这条响应由更外层的 ServerErrorMiddleware 发出，中间件的 send 包装看不到它。

    记不出状态码的话，最该被发现的那类请求在访问日志里会缺一行或者挂着个 200。
    """
    await client.get("/boom")

    event = access_record(access_logs)
    assert event["status_code"] == 500
    assert event["level"] == "warning"


async def test_a_slow_request_is_raised_to_warning(
    access_logs: pytest.LogCaptureFixture,
) -> None:
    async with client_for(make_app(slow_ms=SLOW_MS)) as slow_client:
        await slow_client.get("/slow")

    assert access_record(access_logs)["level"] == "warning"


async def test_a_stream_never_counts_as_a_slow_request(
    access_logs: pytest.LogCaptureFixture,
) -> None:
    """SSE 的耗时是连接活了多久，按它报警的话每次断开都会报一次。"""
    async with client_for(make_app(slow_ms=SLOW_MS)) as slow_client:
        await slow_client.get("/stream")

    assert access_record(access_logs)["level"] == "info"


async def test_the_query_string_is_recorded(
    client: AsyncClient, access_logs: pytest.LogCaptureFixture
) -> None:
    """查询接口不进操作日志，查了什么只有这一行能回答。"""
    await client.get("/ok", params={"pageNum": "3", "userName": "ohh"})

    assert access_record(access_logs)["query"] == {"pageNum": "3", "userName": "ohh"}


async def test_a_token_in_the_query_string_is_masked(
    client: AsyncClient, access_logs: pytest.LogCaptureFixture
) -> None:
    """EventSource 加不了请求头，SSE 的令牌只能走 query，不盖就会落进每一行访问日志。"""
    await client.get("/ok", params={"Authorization": "Bearer abc", "clientid": "web"})

    assert access_record(access_logs)["query"] == {"Authorization": MASK, "clientid": "web"}


def test_the_real_app_records_access_logs_by_default() -> None:
    """装配漏了这一层的话，上面那些测试全绿而线上一条访问日志都没有。"""
    middlewares = [entry.cls for entry in create_app().user_middleware]

    assert AccessLogMiddleware in middlewares


def test_access_logging_can_be_turned_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """网关已经在记同样的东西时要能关掉，省一半日志量。"""
    monkeypatch.setattr(get_settings(), "access_log_enabled", False)

    middlewares = [entry.cls for entry in create_app().user_middleware]

    assert AccessLogMiddleware not in middlewares


# --- 请求体上限 ---


def size_limited_app(max_bytes: int) -> FastAPI:
    application = FastAPI()
    register_exception_handlers(application)
    application.add_middleware(BodySizeLimitMiddleware, max_bytes=max_bytes)

    @application.post("/echo")
    async def echo(payload: dict) -> dict:
        return payload

    @application.post("/upload")
    async def upload(file: Annotated[UploadFile, File()]) -> dict[str, int | None]:
        return {"size": file.size}

    @application.post("/ignores-body")
    async def ignores_body() -> dict[str, bool]:
        return {"ok": True}

    return application


async def test_a_body_within_the_limit_goes_through() -> None:
    async with client_for(size_limited_app(max_bytes=1024)) as limited:
        response = await limited.post("/echo", json={"name": "ohh"})

    assert response.status_code == 200


async def test_an_oversized_json_body_is_rejected_with_413() -> None:
    async with client_for(size_limited_app(max_bytes=1024)) as limited:
        response = await limited.post("/echo", json={"name": "x" * 2000})

    assert response.status_code == 413
    assert response.json()["code"] == "413"


async def test_an_oversized_upload_is_rejected_with_413() -> None:
    """文件那一路是这层中间件唯一的存在理由。

    starlette 的 max_part_size 只管普通表单字段，文件 part 直接写 SpooledTemporaryFile，
    一个字节的上限都没有。
    """
    async with client_for(size_limited_app(max_bytes=1024)) as limited:
        response = await limited.post("/upload", files={"file": ("big.bin", b"x" * 5000)})

    assert response.status_code == 413


async def test_the_rejection_keeps_the_response_envelope() -> None:
    """FastAPI 在解析请求体那段把除 HTTPException 外的异常一律转成 400
    "There was an error parsing the body"。掉进那个分支的话，前端拿到的是英文短语和错的码。
    """
    async with client_for(size_limited_app(max_bytes=1024)) as limited:
        response = await limited.post("/upload", files={"file": ("big.bin", b"x" * 5000)})

    body = response.json()
    assert set(body) == {"code", "msg", "data"}
    assert "上限" in body["msg"]


async def test_a_chunked_body_is_counted_as_it_arrives() -> None:
    """分块传输没有 Content-Length，只看请求头的实现在这里会全放行。"""

    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(5):
            yield b"x" * 500

    async with client_for(size_limited_app(max_bytes=1024)) as limited:
        response = await limited.post(
            "/echo", content=chunks(), headers={"content-type": "application/json"}
        )

    assert response.status_code == 413


async def test_a_forged_content_length_does_not_let_a_body_through() -> None:
    """声明的长度是客户端说了算的，放行之后还要接着数实际收到的字节。"""

    async def chunks() -> AsyncIterator[bytes]:
        yield b"x" * 5000

    async with client_for(size_limited_app(max_bytes=1024)) as limited:
        response = await limited.post(
            "/echo",
            content=chunks(),
            headers={"content-type": "application/json", "content-length": "10"},
        )

    assert response.status_code == 413


async def test_a_body_nobody_reads_is_not_counted() -> None:
    """端点不碰请求体时 receive 一次都不会被调，这一层因此拦不住它。

    记在这里是因为它是有意的：没人读的 body 不进内存也不落磁盘，uvicorn 收完就丢。
    真正要让大请求根本不进机器的是反代那一层。
    """
    async with client_for(size_limited_app(max_bytes=1024)) as limited:
        response = await limited.post("/ignores-body", content=b"x" * 5000)

    assert response.status_code == 200


def test_the_real_app_limits_the_request_body() -> None:
    middlewares = [entry.cls for entry in create_app().user_middleware]

    assert BodySizeLimitMiddleware in middlewares

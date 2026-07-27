import json

import pytest
from httpx import AsyncClient

from app.core.operlog import BusinessType, OperLogRecorder, OperStatus
from app.core.operlog.payload import MASK, MAX_BODY_BYTES, SKIPPED

from .conftest import CollectingSink


async def drain(recorder: OperLogRecorder) -> None:
    """等后台协程把队列写完再断言。"""
    await recorder.aclose()


async def test_successful_call_is_recorded(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    response = await client.post("/users?source=web", json={"username": "ohh", "password": "p"})
    await drain(recorder)

    assert response.status_code == 200
    (event,) = sink.events
    assert event.title == "用户管理"
    assert event.business_type is BusinessType.INSERT
    assert event.status is OperStatus.SUCCESS
    assert event.status_code == 200
    assert event.request_method == "POST"
    assert event.oper_url == "/users"
    assert event.handler.endswith("create_user")
    assert event.cost_ms >= 0
    assert event.error_msg is None


async def test_request_params_capture_query_and_body(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    await client.post("/users?source=web", json={"username": "ohh", "password": "p"})
    await drain(recorder)

    param = json.loads(sink.events[0].oper_param or "")
    assert param["query"] == {"source": "web"}
    assert param["body"]["username"] == "ohh"


async def test_sensitive_fields_are_masked(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    await client.post("/users", json={"username": "ohh", "password": "secret", "nickname": "n"})
    await drain(recorder)

    param = sink.events[0].oper_param or ""
    assert "secret" not in param  # 全局黑名单
    assert MASK in param
    assert json.loads(param)["body"]["nickname"] == MASK  # exclude_params


async def test_response_is_recorded(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    await client.post("/users", json={"username": "ohh"})
    await drain(recorder)

    assert json.loads(sink.events[0].json_result or "") == {"id": 1, "username": "ohh"}


async def test_save_response_false_skips_the_result(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    await client.post("/quiet", json={"a": 1})
    await drain(recorder)

    assert sink.events[0].json_result is None
    assert sink.events[0].oper_param is not None


async def test_save_request_false_skips_the_params(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    await client.post("/no-request-body", json={"a": 1})
    await drain(recorder)

    assert sink.events[0].oper_param is None
    assert sink.events[0].json_result is not None


async def test_unhandled_exception_is_recorded_and_reraised(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    with pytest.raises(ValueError):
        await client.post("/boom")
    await drain(recorder)

    (event,) = sink.events
    assert event.status is OperStatus.FAIL
    assert event.status_code == 500
    assert event.error_msg == "ValueError: 炸了"
    assert event.json_result is None


async def test_mapped_exception_is_recorded_with_the_status_the_client_got(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    """redis 连不上会被异常处理器转成 503，审计日志不能还记成 500。"""
    response = await client.post("/redis-down")
    await drain(recorder)

    assert response.status_code == 503
    (event,) = sink.events
    assert event.status is OperStatus.FAIL
    assert event.status_code == 503
    # 对外脱敏，但审计日志要留下排查用的原文
    assert "redis-master.internal" in (event.error_msg or "")
    assert "redis-master.internal" not in response.text


async def test_http_exception_keeps_its_status_code(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    response = await client.post("/denied")
    await drain(recorder)

    assert response.status_code == 403
    (event,) = sink.events
    assert event.status is OperStatus.FAIL
    assert event.status_code == 403
    assert event.error_msg == "没有权限"


async def test_undecorated_endpoint_is_not_recorded(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    response = await client.get("/plain")
    await drain(recorder)

    assert response.status_code == 200
    assert sink.events == []


async def test_multipart_body_is_skipped(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    await client.post("/upload", files={"file": ("a.txt", b"hello")})
    await drain(recorder)

    assert json.loads(sink.events[0].oper_param or "")["body"] == SKIPPED


async def test_oversized_body_is_skipped(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    await client.post(
        "/upload",
        content=b"x" * (MAX_BODY_BYTES + 1),
        headers={"content-type": "application/json"},
    )
    await drain(recorder)

    assert json.loads(sink.events[0].oper_param or "")["body"] == SKIPPED


async def test_form_body_is_parsed_and_masked(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    await client.post(
        "/upload",
        content=b"username=ohh&password=secret",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    await drain(recorder)

    body = json.loads(sink.events[0].oper_param or "")["body"]
    assert body == {"username": "ohh", "password": MASK}

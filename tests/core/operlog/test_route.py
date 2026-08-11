import json

import pytest
from httpx import AsyncClient

from app.core.operlog import BusinessType, OperatorType, OperLogRecorder, OperStatus
from app.core.operlog.payload import MAX_BODY_BYTES, SKIPPED
from app.core.redact import MASK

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


async def test_validation_error_keeps_the_status_the_client_got(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    """入参校验失败客户端拿到的是 422，映射表里没有它，不能被算成 500。"""
    response = await client.post("/users", json=["列表不是字典"])
    await drain(recorder)

    assert response.status_code == 422
    (event,) = sink.events
    assert event.status is OperStatus.FAIL
    assert event.status_code == 422
    assert "dict_type" in (event.error_msg or "")


async def test_validation_error_does_not_record_the_submitted_value(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    """pydantic 的报错原文带着用户提交的原值，落进 error_msg 就绕开了 oper_param 的脱敏。"""
    await client.post("/users", json=["列表不是字典", {"password": "hunter2"}])
    await drain(recorder)

    (event,) = sink.events
    assert "hunter2" not in (event.error_msg or "")
    assert MASK in (event.oper_param or "")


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


# --- 操作人和租户 -------------------------------------------------------------


async def test_an_anonymous_call_has_no_operator(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    """登录、发码这类接口没有身份可记，两列都是空的——是事实，不是漏采。"""
    await client.post("/users", json={"username": "ohh"})
    await drain(recorder)

    assert sink.events[0].oper_name is None
    assert sink.events[0].tenant_id is None


async def test_a_signed_in_call_records_who_and_which_tenant(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    """ "谁干的"是操作日志唯一的价值。认证依赖把会话挂进 request.state，采集端从那里取。"""
    await client.post("/signed-in")
    await drain(recorder)

    assert sink.events[0].oper_name == "alice"
    assert sink.events[0].tenant_id == "000001"


async def test_a_signed_in_call_records_the_department(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    """部门名在登录时就查好存进会话了，这里不查库。"""
    await client.post("/signed-in")
    await drain(recorder)

    assert sink.events[0].dept_name == "研发部"


async def test_the_operator_type_defaults_to_the_backend(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    """和 RuoYi 一样由接口自己声明，不去猜；绝大多数标了日志的接口都是后台管理接口。"""
    await client.post("/users", json={"username": "ohh"})
    await drain(recorder)

    assert sink.events[0].operator_type is OperatorType.MANAGE


async def test_an_endpoint_can_declare_another_operator_type(
    client: AsyncClient, recorder: OperLogRecorder, sink: CollectingSink
) -> None:
    await client.post("/from-app")
    await drain(recorder)

    assert sink.events[0].operator_type is OperatorType.MOBILE

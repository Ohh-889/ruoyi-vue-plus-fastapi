import asyncio
import logging
from datetime import UTC, datetime

from app.core.operlog import (
    BusinessType,
    OperatorType,
    OperLogEvent,
    OperLogRecorder,
    OperStatus,
)
from app.core.operlog.recorder import event_to_dict

from .conftest import CollectingSink, ExplodingSink


def make_event(url: str = "/users") -> OperLogEvent:
    return OperLogEvent(
        title="用户管理",
        business_type=BusinessType.INSERT,
        operator_type=OperatorType.MANAGE,
        status=OperStatus.SUCCESS,
        tenant_id="000000",
        handler="tests.create_user",
        request_method="POST",
        oper_url=url,
        oper_ip="127.0.0.1",
        oper_name=None,
        dept_name=None,
        oper_param=None,
        json_result=None,
        error_msg=None,
        status_code=200,
        cost_ms=1,
        oper_time=datetime.now(UTC),
    )


async def test_events_reach_the_sink() -> None:
    sink = CollectingSink()
    recorder = OperLogRecorder(sink)

    recorder.emit(make_event())
    await recorder.aclose()

    assert len(sink.events) == 1


async def test_events_are_written_in_batches() -> None:
    sink = CollectingSink()
    recorder = OperLogRecorder(sink, batch_size=10)

    for index in range(25):
        recorder.emit(make_event(f"/users/{index}"))
    await recorder.aclose()

    assert len(sink.events) == 25


async def test_emit_never_blocks_when_the_queue_is_full(caplog) -> None:
    sink = CollectingSink()
    recorder = OperLogRecorder(sink, maxsize=2)
    # 先把消费协程堵住，让队列真的能满
    recorder._queue.put_nowait(make_event())
    recorder._queue.put_nowait(make_event())

    with caplog.at_level(logging.WARNING):
        recorder.emit(make_event("/dropped"))  # 不抛异常，只告警

    assert "队列已满" in caplog.text


async def test_consumer_survives_a_failing_sink() -> None:
    sink = ExplodingSink()
    recorder = OperLogRecorder(sink, batch_size=1)

    recorder.emit(make_event("/first"))
    await asyncio.sleep(0)
    recorder.emit(make_event("/second"))
    await recorder.aclose()

    # sink 每次都抛，但两批都被尝试过，说明消费协程没死
    assert sink.calls == 2


async def test_a_crashed_consumer_is_reported(caplog, monkeypatch) -> None:
    """协程死了下次 emit 会重建，但中间丢的事件只有这条日志能说明。"""
    recorder = OperLogRecorder(CollectingSink())

    async def broken_get() -> OperLogEvent:
        raise RuntimeError("队列绑在了别的事件循环上")

    monkeypatch.setattr(recorder._queue, "get", broken_get)

    with caplog.at_level(logging.ERROR):
        recorder.emit(make_event())
        await asyncio.sleep(0.01)

    assert "意外退出" in caplog.text


async def test_aclose_drains_pending_events() -> None:
    sink = CollectingSink()
    recorder = OperLogRecorder(sink)
    for index in range(5):
        recorder.emit(make_event(f"/users/{index}"))

    await recorder.aclose()

    assert len(sink.events) == 5


async def test_aclose_is_idempotent() -> None:
    recorder = OperLogRecorder(CollectingSink())

    await recorder.aclose()
    await recorder.aclose()


def test_event_to_dict_serialises_the_timestamp() -> None:
    event = make_event()

    data = event_to_dict(event)

    assert data["oper_time"] == event.oper_time.isoformat()
    assert data["business_type"] == "insert"

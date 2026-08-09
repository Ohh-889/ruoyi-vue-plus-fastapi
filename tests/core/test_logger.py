"""日志渲染链。

直接构造 ProcessorFormatter 来验，不调 setup_logging：那个函数改的是进程级配置，
在测试里调一次会把后面所有用例的日志输出一起换掉。

这里盯两件事：第三方库那条路（不经过 structlog 的记录）有没有补齐共享字段，
以及 JSON 那一路有没有把堆栈留住。
"""

from __future__ import annotations

import json
import logging

import pytest
import structlog

from app.core.logger import _render_chain, _shared_processors
from app.core.requestid import NO_REQUEST_ID


def make_formatter(*, use_json: bool) -> structlog.stdlib.ProcessorFormatter:
    return structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            *_render_chain(use_json),
        ],
        foreign_pre_chain=_shared_processors(),
    )


def make_record(*, exc_info: object = None) -> logging.LogRecord:
    """一条没经过 structlog 的记录，uvicorn 和 SQLAlchemy 打的就长这样。"""
    return logging.LogRecord(
        "uvicorn.error",
        logging.ERROR,
        __file__,
        1,
        "启动失败：%s",
        ("端口被占用",),
        exc_info,  # type: ignore[arg-type]
    )


def test_a_third_party_record_is_rendered_as_json() -> None:
    rendered = json.loads(make_formatter(use_json=True).format(make_record()))

    assert rendered["event"] == "启动失败：端口被占用"
    assert rendered["logger"] == "uvicorn.error"
    assert rendered["level"] == "error"
    assert rendered["timestamp"]


def test_a_third_party_record_also_gets_a_request_id() -> None:
    """少了它，按 request_id 过滤时会把第三方库那几行整批漏掉。"""
    rendered = json.loads(make_formatter(use_json=True).format(make_record()))

    assert rendered["request_id"] == NO_REQUEST_ID


def test_json_keeps_the_traceback() -> None:
    """回归：不加 format_exc_info 的话这里会是 `<traceback object at 0x...>`，堆栈就丢了。"""
    try:
        raise RuntimeError("炸了")
    except RuntimeError:
        record = make_record(exc_info=True)
        record.exc_info = __import__("sys").exc_info()
        rendered = json.loads(make_formatter(use_json=True).format(record))

    assert "Traceback (most recent call last)" in rendered["exception"]
    assert "RuntimeError: 炸了" in rendered["exception"]


def test_uvicorns_duplicate_colored_message_is_dropped() -> None:
    """uvicorn 每条日志都在 extra 里带一份带 ANSI 码的同内容消息，进 JSON 只是噪音。"""
    record = make_record()
    record.color_message = "Started server process [\x1b[36m%d\x1b[0m]"  # type: ignore[attr-defined]

    rendered = json.loads(make_formatter(use_json=True).format(record))

    assert "color_message" not in rendered


def test_json_survives_a_value_that_is_not_json_native() -> None:
    """default=str 的意义：少了它，带一个 Decimal 的日志会在序列化时炸掉，那行就没了。"""
    from decimal import Decimal

    record = make_record()
    record.amount = Decimal("1.50")  # type: ignore[attr-defined]

    rendered = json.loads(make_formatter(use_json=True).format(record))

    assert rendered["amount"] == "1.50"


@pytest.mark.parametrize("use_json", [True, False])
def test_both_shapes_render_without_blowing_up(use_json: bool) -> None:
    assert make_formatter(use_json=use_json).format(make_record())

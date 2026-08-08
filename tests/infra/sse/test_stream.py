from __future__ import annotations

import json

from app.infra.realtime.constants import CONNECTION_CLOSED
from app.infra.sse.stream import (
    SSE_HEADERS,
    format_close,
    format_comment,
    format_event,
    format_retry,
)


def test_a_comment_line_carries_no_event() -> None:
    assert format_comment("ping") == ": ping\n\n"


def test_the_reconnect_delay_is_sent_as_a_retry_field() -> None:
    assert format_retry(5000) == "retry: 5000\n\n"


def test_an_event_ends_with_a_blank_line() -> None:
    assert format_event("message", '{"a":1}') == 'event: message\ndata: {"a":1}\n\n'


def test_every_line_of_a_multiline_payload_gets_its_own_data_prefix() -> None:
    """少了这一步，浏览器只会拿到第一行，后面的内容被当成语法错误丢掉。"""
    assert format_event("message", "one\ntwo") == "event: message\ndata: one\ndata: two\n\n"


def test_the_close_event_carries_the_code_the_frontend_branches_on() -> None:
    frame = format_close(1008, "登录状态已失效")

    assert frame.startswith("event: close\ndata: ")

    envelope = json.loads(frame.removeprefix("event: close\ndata: ").strip())

    assert envelope["type"] == CONNECTION_CLOSED
    assert envelope["data"] == {"code": 1008, "reason": "登录状态已失效"}


def test_buffering_is_turned_off_for_proxies() -> None:
    """少了这几个头，本地一切正常，上了 Nginx 事件流会被攒着不发。"""
    assert SSE_HEADERS["X-Accel-Buffering"] == "no"
    assert "no-transform" in SSE_HEADERS["Cache-Control"]

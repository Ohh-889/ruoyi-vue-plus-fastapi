"""请求 id 上下文。

这个值会被原样写进每一行日志，还会跟着响应头回到调用方，所以"认不认入站头"那个分支
和入站头的形状校验都要盯着。
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.config import get_settings
from app.core import requestid
from app.core.requestid import (
    NO_REQUEST_ID,
    add_request_id,
    get_request_id,
    new_request_id,
    resolve_request_id,
    set_request_id,
)

INBOUND = "abc-123_XYZ.0"


@pytest.fixture(autouse=True)
def _clean_context() -> Iterator[None]:
    # ContextVar 不会随用例结束而清空，同步用例又都跑在同一个上下文里，不复位会漏到下一条
    token = requestid._current_request_id.set(None)
    try:
        yield
    finally:
        requestid._current_request_id.reset(token)


@pytest.fixture
def trusting_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "trust_proxy", True)


def test_there_is_no_request_id_outside_a_request() -> None:
    assert get_request_id() is None


def test_a_fresh_id_is_unique_per_request() -> None:
    assert new_request_id() != new_request_id()


def test_a_forged_header_is_ignored_while_the_proxy_is_not_trusted() -> None:
    """默认不信：认了它别人就能把自己的日志混进另一次请求的 id 底下。"""
    assert resolve_request_id(INBOUND) != INBOUND


def test_the_header_is_used_once_the_proxy_is_trusted(trusting_proxy: None) -> None:
    assert resolve_request_id(INBOUND) == INBOUND


def test_a_trusted_proxy_without_the_header_gets_a_fresh_id(trusting_proxy: None) -> None:
    assert resolve_request_id(None)


@pytest.mark.parametrize(
    "inbound",
    [
        "2026-08-09 12:00:00 ERROR [x] app: 伪造的一行\n真正的下一行",
        "有中文",
        "a" * 65,
        "",
    ],
)
def test_a_malformed_header_is_replaced_even_by_a_trusted_proxy(
    inbound: str, trusting_proxy: None
) -> None:
    """换行符最要紧：放行它等于让调用方往日志里插自己写的行。"""
    resolved = resolve_request_id(inbound)

    assert resolved != inbound
    assert "\n" not in resolved


def test_the_processor_stamps_the_current_request_onto_the_event() -> None:
    set_request_id("cafe1234")

    stamped = add_request_id(None, "info", {"event": "订单创建失败"})

    assert stamped["request_id"] == "cafe1234"


def test_the_processor_marks_events_that_belong_to_no_request() -> None:
    """启动期和后台任务也要有值，缺字段会让按 request_id 过滤的查询把它们整批漏掉。"""
    stamped = add_request_id(None, "info", {"event": "relay 已启动"})

    assert stamped["request_id"] == NO_REQUEST_ID


def test_the_processor_keeps_the_rest_of_the_event() -> None:
    stamped = add_request_id(None, "info", {"event": "扇出完成", "msg_id": 7})

    assert stamped["event"] == "扇出完成"
    assert stamped["msg_id"] == 7

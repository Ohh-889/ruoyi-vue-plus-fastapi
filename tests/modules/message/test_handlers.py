from __future__ import annotations

from typing import Any

import pytest

from app.core.codes import Code
from app.core.tenant import get_current_tenant_id
from app.infra.db.identity import get_current_operator
from app.infra.realtime import InboundDispatcher, InboundMessage
from app.infra.realtime.constants import MESSAGE_ERROR
from app.modules.message.constants import BROADCAST_SEND, DIRECT_SEND
from app.modules.message.handlers import register_handlers
from app.modules.message.service import MessageService


class _Replies:
    """记下回给这条连接的每一条信封。"""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def __call__(
        self,
        data: object = None,
        *,
        message_type: str | None = None,
        code: str = Code.SUCCESS,
        msg: str = "ok",
    ) -> None:
        self.sent.append({"type": message_type, "code": code, "msg": msg, "data": data})


class _Admins:
    def __init__(self, *super_admins: int) -> None:
        self._super_admins = set(super_admins)

    async def is_super_admin(self, user_id: int) -> bool:
        return user_id in self._super_admins


class _Deliveries:
    """记下用例交出去的投递。用例不认识连接，能观察的只有这个。"""

    def __init__(self) -> None:
        self.targeted: list[tuple[list[int], Any]] = []
        self.broadcasts: list[tuple[Any, str | None]] = []

    async def publish(self, recipients: list[int], payload: object) -> int:
        self.targeted.append((recipients, payload))
        return len(recipients)

    async def broadcast(self, payload: object, *, tenant_id: str | None = None) -> int:
        self.broadcasts.append((payload, tenant_id))
        return 1


def _dispatcher(deliveries: _Deliveries, *super_admins: int) -> InboundDispatcher:
    dispatcher = InboundDispatcher()
    service = MessageService(deliveries.publish, deliveries.broadcast, _Admins(*super_admins))
    register_handlers(dispatcher, service)
    return dispatcher


def _message(message_type: str, data: dict[str, object], reply: _Replies) -> InboundMessage:
    return InboundMessage(
        type=message_type,
        request_id="c_1",
        user_id=42,
        tenant_id="000000",
        dept_id=103,
        connection_id="c1",
        data=data,
        reply=reply,
    )


async def test_a_direct_send_reaches_the_use_case_and_gets_the_message_id() -> None:
    """成功也要回执：客户端发了带 id 的命令，不回它那边的 pending 永远悬着。"""
    deliveries = _Deliveries()
    replies = _Replies()

    await _dispatcher(deliveries).dispatch(
        _message(DIRECT_SEND, {"recipients": [42], "body": {"content": "hi"}}, replies)
    )

    recipients, payload = deliveries.targeted[0]

    assert recipients == [42]
    assert payload["body"] == {"content": "hi"}
    assert replies.sent == [
        {"type": None, "code": "0000", "msg": "ok", "data": {"message_id": payload["message_id"]}}
    ]


async def test_a_broadcast_is_confined_to_the_senders_tenant() -> None:
    """范围取发送者的租户，不接受客户端指定 —— 那等于让人自己挑要广播给哪个租户。"""
    deliveries = _Deliveries()

    await _dispatcher(deliveries, 42).dispatch(
        _message(BROADCAST_SEND, {"body": {"content": "维护通知"}}, _Replies())
    )

    assert deliveries.broadcasts[0][1] == "000000"


async def test_a_broadcast_by_an_ordinary_user_gets_the_mapped_envelope() -> None:
    deliveries = _Deliveries()
    replies = _Replies()

    await _dispatcher(deliveries).dispatch(
        _message(BROADCAST_SEND, {"body": {"content": "hi"}}, replies)
    )

    assert deliveries.broadcasts == []
    assert replies.sent == [
        {"type": MESSAGE_ERROR, "code": "403", "msg": "没有权限群发消息", "data": None}
    ]


async def test_a_rejected_recipient_gets_the_mapped_envelope() -> None:
    deliveries = _Deliveries()
    replies = _Replies()

    await _dispatcher(deliveries).dispatch(
        _message(DIRECT_SEND, {"recipients": [7], "body": {"content": "hi"}}, replies)
    )

    assert deliveries.targeted == []
    assert replies.sent == [
        {"type": MESSAGE_ERROR, "code": "403", "msg": "没有权限发送给指定用户", "data": None}
    ]


@pytest.mark.parametrize(
    ("message_type", "data"),
    [
        pytest.param(DIRECT_SEND, {"recipients": [42]}, id="定向缺 body"),
        pytest.param(DIRECT_SEND, {"body": {}}, id="定向缺 recipients"),
        pytest.param(DIRECT_SEND, {"recipients": [], "body": {}}, id="定向收件人为空"),
        pytest.param(DIRECT_SEND, {"recipients": "42", "body": {}}, id="定向收件人不是数组"),
        pytest.param(BROADCAST_SEND, {}, id="群发缺 body"),
    ],
)
async def test_a_malformed_payload_gets_a_400_envelope(
    message_type: str, data: dict[str, object]
) -> None:
    deliveries = _Deliveries()
    replies = _Replies()

    await _dispatcher(deliveries, 42).dispatch(_message(message_type, data, replies))

    assert deliveries.targeted == []
    assert deliveries.broadcasts == []
    assert [(reply["type"], reply["code"]) for reply in replies.sent] == [(MESSAGE_ERROR, "400")]


async def test_an_empty_recipient_list_is_not_treated_as_a_broadcast() -> None:
    """回归：空收件人曾经表示群发。一次手滑的定向投递因此会变成给全租户广播。"""
    deliveries = _Deliveries()

    await _dispatcher(deliveries, 42).dispatch(
        _message(DIRECT_SEND, {"recipients": [], "body": {"content": "hi"}}, _Replies())
    )

    assert deliveries.broadcasts == []


async def test_the_use_case_runs_inside_the_data_scope() -> None:
    """长连接不是请求，这一步漏了业务查询就不补租户条件、审计列也是空的。"""
    seen: list[tuple[str | None, int | None, int | None]] = []

    class _Watching(_Deliveries):
        async def publish(self, recipients: list[int], payload: object) -> int:
            operator = get_current_operator()
            seen.append(
                (
                    get_current_tenant_id(),
                    operator.user_id if operator else None,
                    operator.dept_id if operator else None,
                )
            )
            return 1

    await _dispatcher(_Watching()).dispatch(
        _message(DIRECT_SEND, {"recipients": [42], "body": {}}, _Replies())
    )

    assert seen == [("000000", 42, 103)]


async def test_the_data_scope_is_restored_afterwards() -> None:
    """用 scope 而不是 set_*：接收循环整个连接期间是同一个 task，不复位会串到下一条消息。"""
    await _dispatcher(_Deliveries()).dispatch(
        _message(DIRECT_SEND, {"recipients": [42], "body": {}}, _Replies())
    )

    assert get_current_tenant_id() is None
    assert get_current_operator() is None

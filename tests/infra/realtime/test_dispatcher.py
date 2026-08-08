from __future__ import annotations

import pytest

from app.infra.realtime import (
    DuplicateHandler,
    InboundDispatcher,
    InboundMessage,
    UnsupportedMessageType,
    get_dispatcher,
    set_dispatcher,
)


async def _noop(message: InboundMessage) -> None:
    return None


def _message(message_type: str) -> InboundMessage:
    return InboundMessage(
        type=message_type,
        request_id=None,
        user_id=7,
        tenant_id="000000",
        dept_id=None,
        connection_id="c1",
        data={},
        reply=_noop,  # type: ignore[arg-type]
    )


async def test_a_command_goes_to_the_handler_registered_for_its_type() -> None:
    seen: list[str] = []

    async def handle(message: InboundMessage) -> None:
        seen.append(message.type)

    dispatcher = InboundDispatcher()
    dispatcher.register("chat.message.send", handle)
    dispatcher.register("chat.message.read", _noop)

    await dispatcher.dispatch(_message("chat.message.send"))

    assert seen == ["chat.message.send"]


async def test_an_unregistered_type_is_refused_loudly() -> None:
    """静默丢弃会让"客户端发了但服务端没反应"变成一次没有任何痕迹的失败。"""
    dispatcher = InboundDispatcher()

    with pytest.raises(UnsupportedMessageType) as error:
        await dispatcher.dispatch(_message("nobody.claims.this"))

    assert error.value.message_type == "nobody.claims.this"


def test_registering_the_same_type_twice_is_refused() -> None:
    """后来者覆盖的话，哪个处理器生效取决于 import 顺序，而且不报错。"""
    dispatcher = InboundDispatcher()
    dispatcher.register("chat.message.send", _noop)

    with pytest.raises(DuplicateHandler):
        dispatcher.register("chat.message.send", _noop)


def test_the_registered_types_are_listed_for_troubleshooting() -> None:
    dispatcher = InboundDispatcher()
    dispatcher.register("chat.message.read", _noop)
    dispatcher.register("chat.message.send", _noop)

    assert dispatcher.types() == ["chat.message.read", "chat.message.send"]


def test_the_dispatcher_can_be_replaced_and_reset() -> None:
    replacement = InboundDispatcher()
    set_dispatcher(replacement)

    assert get_dispatcher() is replacement

    set_dispatcher(None)

    assert get_dispatcher() is not replacement

from __future__ import annotations

import asyncio

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.realtime import ConnectionRegistry, ManagedConnection


class FakeSink:
    """一个可控的传输端：能卡住发送、能让发送失败、能记下关闭参数。"""

    def __init__(
        self,
        *,
        fail_send: bool = False,
        send_gate: asyncio.Event | None = None,
    ) -> None:
        self.opened = False
        self.fail_send = fail_send
        self.send_gate = send_gate
        self.messages: list[str] = []
        self.close_args: dict[str, object] | None = None

    async def open(self) -> None:
        self.opened = True

    async def send_text(self, text: str) -> None:
        if self.fail_send:
            raise RuntimeError("connection lost")
        if self.send_gate is not None:
            await self.send_gate.wait()
        self.messages.append(text)

    async def close(self, *, code: int, reason: str) -> None:
        self.close_args = {"code": code, "reason": reason}


async def connect(
    registry: ConnectionRegistry,
    sink: FakeSink,
    user_id: int,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
    **options: float | int,
) -> ManagedConnection:
    return await registry.connect(
        sink,
        user_id,
        tenant_id=tenant_id,
        transport="fake",
        **options,  # type: ignore[arg-type]
    )

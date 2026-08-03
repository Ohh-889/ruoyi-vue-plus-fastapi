"""把 Starlette 的 WebSocket 接成实时推送的传输端。"""

from __future__ import annotations

from fastapi import WebSocket


class WebSocketSink:
    """转发到 WebSocket 本身，关闭码原样写进关闭帧。"""

    __slots__ = ("websocket",)

    def __init__(self, websocket: WebSocket) -> None:
        self.websocket = websocket

    async def open(self) -> None:
        await self.websocket.accept()

    async def send_text(self, text: str) -> None:
        await self.websocket.send_text(text)

    async def close(self, *, code: int, reason: str) -> None:
        await self.websocket.close(code=code, reason=reason)

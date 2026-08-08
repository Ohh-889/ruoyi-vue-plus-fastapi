"""把 Starlette 的 WebSocket 接成实时推送的传输端。"""

from __future__ import annotations

from fastapi import WebSocket


class WebSocketSink:
    """转发到 WebSocket 本身，关闭码原样写进关闭帧。

    这层包装只值 40 字节（`__slots__` 挡掉了 `__dict__`），而且不复制 WebSocket 对象，
    只存一个引用 —— 那个对象是 Starlette 为每条连接建的，包不包装它都在。
    """

    __slots__ = ("websocket",)

    def __init__(self, websocket: WebSocket) -> None:
        # Starlette 的连接对象。收发和关闭全部转给它，这个类不持有任何自己的状态。
        self.websocket = websocket

    async def open(self) -> None:
        """完成握手。没 accept 的 WebSocket 收发都会抛错。

        由注册表在登记连接之前调，所以进了注册表的连接一定已经可以收发了。
        """
        await self.websocket.accept()

    async def send_text(self, text: str) -> None:
        """写一个文本帧。只被这条连接的写协程串行调用，不需要自己加锁。"""
        await self.websocket.send_text(text)

    async def close(self, *, code: int, reason: str) -> None:
        """发关闭帧。code 是 RFC 6455 关闭码，前端在 onclose 里按它分流。

        对已经断开的连接调它会抛异常，由 ManagedConnection.close 兜住并记 debug。
        """
        await self.websocket.close(code=code, reason=reason)

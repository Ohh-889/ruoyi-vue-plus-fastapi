"""请求 id。

挂在中间件栈的最外层：它设的 id 要能出现在下游每一行日志里，也包括访问日志那两行。
"""

from __future__ import annotations

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.requestid import REQUEST_ID_HEADER, resolve_request_id, set_request_id


class RequestIdMiddleware:
    """给每个 HTTP 请求定下 id，写进日志上下文，并在响应头上带回去。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = resolve_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        set_request_id(request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                # 用 setdefault：异常处理器构造的响应已经自己带上了这个头，未处理异常那条
                # 响应根本走不到这里，只有正常响应需要在这里补。
                MutableHeaders(scope=message).setdefault(REQUEST_ID_HEADER, request_id)
            await send(message)

        await self.app(scope, receive, send_with_request_id)

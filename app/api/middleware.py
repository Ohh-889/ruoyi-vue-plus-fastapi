"""全局中间件。只放跨模块、不属于任何业务的东西。

写成纯 ASGI 而不是 `BaseHTTPMiddleware`：这里只需要在响应头上补一个字段，用不着把请求和
响应包成 `Request` / `Response`。`BaseHTTPMiddleware` 会把下游整个跑到另一个 task 上再转发
响应体，项目里的 SSE 和 WebSocket 长连接没有理由去承担这层风险。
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

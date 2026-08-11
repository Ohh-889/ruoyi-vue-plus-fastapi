"""全局中间件。只放跨模块、不属于任何业务的东西，一个中间件一个文件。

写成纯 ASGI 而不是 `BaseHTTPMiddleware`：这里只需要在响应头上补一个字段、在响应开始时读一
个状态码，用不着把请求和响应包成 `Request` / `Response`。`BaseHTTPMiddleware` 会把下游整个
跑到另一个 task 上再转发响应体，项目里的 SSE 和 WebSocket 长连接没有理由去承担这层风险。

装配顺序在 `app/bootstrap.py`，各文件的模块说明写了自己该待在栈的哪一层。
"""

from __future__ import annotations

from app.api.middleware.access_log import AccessLogMiddleware
from app.api.middleware.body_limit import BodySizeLimitMiddleware, RequestBodyTooLarge
from app.api.middleware.request_id import RequestIdMiddleware

__all__ = [
    "AccessLogMiddleware",
    "BodySizeLimitMiddleware",
    "RequestBodyTooLarge",
    "RequestIdMiddleware",
]

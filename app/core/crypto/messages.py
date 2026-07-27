"""换掉请求体 / 响应体，同时把跟着内容走的那几个头重算一遍。

这里只管"怎么替换"，不知道换进去的是密文还是别的什么。加密策略在 route.py。

ASGI 的请求体是一个 `receive` 协程，不像 Servlet 那样要继承 wrapper 覆盖一堆方法，
所以两个方向加起来三十行。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Message

# 这两个头描述的是内容本身，换了内容就必须重算，不能沿用原来的
CONTENT_HEADERS = (b"content-type", b"content-length")


def replace_request_body(request: Request, body: bytes, *, content_type: str) -> Request:
    """拿新 body 造一个 Request，其余的头（认证、trace）原样带过去。

    content_type 必须由调用方给出真实值：客户端为了送二进制内容声明的类型（text/plain
    一类）不改的话，FastAPI 会照着它去解析已经换成 JSON 的新 body，直接失败。
    """
    scope = dict(request.scope)
    scope["headers"] = _rewrite_headers(request.scope["headers"], content_type, len(body))

    async def receive() -> Message:
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive)


def replace_response_body(
    response: Response,
    body: bytes,
    *,
    media_type: str,
    extra_headers: Mapping[str, str] | None = None,
) -> Response:
    """拿新 body 造一个 Response，状态码和原有的头都保留。

    Set-Cookie、Retry-After 这些是上游按业务语义设的，丢掉会出问题；
    content-type / content-length 相反，必须用新 body 的。
    """
    replaced = Response(content=body, status_code=response.status_code, media_type=media_type)
    for key, value in response.headers.items():
        if key.lower().encode() not in CONTENT_HEADERS:
            replaced.headers.append(key, value)
    for key, value in (extra_headers or {}).items():
        replaced.headers[key] = value
    return replaced


def _rewrite_headers(
    headers: Iterable[tuple[bytes, bytes]], content_type: str, length: int
) -> list[tuple[bytes, bytes]]:
    kept = [(key, value) for key, value in headers if key.lower() not in CONTENT_HEADERS]
    kept.append((b"content-type", content_type.encode()))
    kept.append((b"content-length", str(length).encode()))
    return kept

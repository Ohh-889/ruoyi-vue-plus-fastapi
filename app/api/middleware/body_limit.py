"""请求体大小上限。

挂在中间件栈的最内层：它靠包装 `receive` 生效，超限时下游一个字节都不该读到。
"""

from __future__ import annotations

from http import HTTPStatus

from pydantic import ByteSize
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class RequestBodyTooLarge(HTTPException):
    """请求体超过了全局上限。

    继承 starlette 的 `HTTPException` 不是图省事：FastAPI 解析请求体那一段
    （`fastapi/routing.py`）把 `except HTTPException: raise` 单列成一个分支，注释写的就是
    "中间件抛的 HTTPException 要原样再抛一次"；换成任何别的异常类型都会掉进它下面那个
    `except Exception`，被转成 400 "There was an error parsing the body"。
    """

    def __init__(self, size: int, limit: int) -> None:
        # detail 直接就是对外文案。这里没有需要藏的东西：两个数字都是调用方自己知道的。
        super().__init__(
            status_code=int(HTTPStatus.REQUEST_ENTITY_TOO_LARGE),
            detail=f"请求内容过大，上限 {ByteSize(limit).human_readable()}",
        )
        self.size = size
        self.limit = limit


class BodySizeLimitMiddleware:
    """请求体超过上限就拒掉，边收边数。

    数的是 `receive` 收到的实际字节，不是只看 `Content-Length`：后者是客户端声明的，
    `Transfer-Encoding: chunked` 根本没有这个头。声明了的走快速路径，第一个字节都不用读。

    **这一层省的是磁盘和内存，不是带宽。** 拒绝发生在 ASGI 层，那时数据已经过了网卡，而且
    响应发完之后 uvicorn 仍要把剩余请求体读掉才能复用连接。真正让 5GB 不进机器的只有反代
    （nginx 的 `client_max_body_size`），两层各管一段。

    各个上传接口自己的上限（`OSS_MAX_UPLOAD_SIZE`、`EXCEL_IMPORT_MAX_SIZE`）不受影响，
    那些是业务约束，判在接口层，给的是"文件太大，请拆分"这类具体文案。这一层是兜底，
    防的是没人管的入口和恶意请求。
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = _declared_length(Headers(scope=scope))
        received = 0

        async def receive_with_limit() -> Message:
            nonlocal received
            # 抛在 receive 里而不是进这个中间件时：中间件包在 ExceptionMiddleware 外面，
            # 在这里直接抛谁都接不住，只会掉进最外层兜底变成 500。而 receive 是下游调的，
            # 那时调用栈已经在 ExceptionMiddleware 里面，413 才转得出来。
            if declared is not None and declared > self._max_bytes:
                raise RequestBodyTooLarge(declared, self._max_bytes)
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self._max_bytes:
                    raise RequestBodyTooLarge(received, self._max_bytes)
            return message

        await self.app(scope, receive_with_limit, send)


def _declared_length(headers: Headers) -> int | None:
    """客户端声明的请求体长度。没声明或者不是个数字都返回 None，交给计数那条路。"""
    raw = headers.get("content-length")
    if raw is None or not raw.isdigit():
        return None
    return int(raw)

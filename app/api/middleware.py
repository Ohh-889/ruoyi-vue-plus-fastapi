"""全局中间件。只放跨模块、不属于任何业务的东西。

写成纯 ASGI 而不是 `BaseHTTPMiddleware`：这里只需要在响应头上补一个字段、在响应开始时读一
个状态码，用不着把请求和响应包成 `Request` / `Response`。`BaseHTTPMiddleware` 会把下游整个
跑到另一个 task 上再转发响应体，项目里的 SSE 和 WebSocket 长连接没有理由去承担这层风险。
"""

from __future__ import annotations

import time
from http import HTTPStatus

import structlog
from pydantic import ByteSize
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.clientip import client_ip
from app.core.redact import MASK, is_sensitive
from app.core.requestid import REQUEST_ID_HEADER, resolve_request_id, set_request_id

logger = structlog.get_logger(__name__)

# SSE 的响应类型。这类响应的耗时是连接活了多久，不是处理有多慢。
_STREAM_CONTENT_TYPE = "text/event-stream"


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


class AccessLogMiddleware:
    """每个 HTTP 请求出两行日志：`请求开始` 和 `请求完成`。

    覆盖的是操作日志覆盖不到的那一半。`@oper_log` 只标增删改，查询接口一条记录都不留，
    "这个列表接口今天被谁按什么条件查过、慢不慢"没有别的地方能回答。

    两行都要，不是只留完成那行：进程被 kill、请求打满超时、端点卡在某个 await 上不返回时，
    完成那行永远不会出现，只有开始那行能证明这次请求到过服务端。两行靠 `request_id` 配对，
    开始那行的 `timestamp` 就是请求到达的时刻，完成那行的 `duration_ms` 是它跑了多久。

    只记元数据，不读 body。读请求体要把 ASGI 的 receive 流消费掉再塞回去，读响应体要缓冲
    整个 body —— 后者遇上 SSE 会一直等到连接关闭，那条流永远不结束。请求体的采集由操作
    日志在 Route 层做，它拿得到 endpoint 的声明，知道哪些字段要按业务规则排除。

    uvicorn 自带的 access log 是同一件事的弱化版（没有耗时、没有请求 id），
    `app/core/logger.py` 把它压到 WARNING 关掉了，两边同时开会让每个请求出三行。
    """

    def __init__(self, app: ASGIApp, *, slow_ms: int) -> None:
        self.app = app
        self._slow_ms = slow_ms

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # WebSocket 不走这里：它的生命周期是一条长连接，`infra/realtime` 自己记建连和断开。
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        # 这四个字段两行都要，绑一次，免得两处各写一遍再慢慢写岔。
        log = logger.bind(
            method=request.method,
            path=request.url.path,
            client_ip=client_ip(request),
            query=_safe_query(request),
        )
        log.info("请求开始")

        started = time.perf_counter()
        # 未处理异常会穿过这一层，由更外层的 ServerErrorMiddleware 转成 500，那种情况下面
        # 这个 send 包装根本不会被调到。所以默认值取 500，它就是客户端真实拿到的码。
        status_code = int(HTTPStatus.INTERNAL_SERVER_ERROR)
        streaming = False

        async def send_with_capture(message: Message) -> None:
            nonlocal status_code, streaming
            if message["type"] == "http.response.start":
                status_code = message["status"]
                content_type = Headers(raw=message["headers"]).get("content-type", "")
                streaming = content_type.startswith(_STREAM_CONTENT_TYPE)
            await send(message)

        try:
            await self.app(scope, receive, send_with_capture)
        finally:
            # 放 finally 而不是正常返回之后：未处理异常同样要留下这一行，而那次请求恰好是
            # 最需要知道它打在哪个接口上的。
            self._log_completion(log, status_code=status_code, streaming=streaming, started=started)

    def _log_completion(
        self,
        log: structlog.stdlib.BoundLogger,
        *,
        status_code: int,
        streaming: bool,
        started: float,
    ) -> None:
        duration_ms = int((time.perf_counter() - started) * 1000)
        # 流式响应的耗时是连接活了多久，拿它比阈值的话每条 SSE 断开都会报一次慢请求。
        slow = not streaming and duration_ms >= self._slow_ms
        emit = log.warning if slow or status_code >= 500 else log.info
        emit("请求完成", status_code=status_code, duration_ms=duration_ms)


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

    对标 RuoYi 的 `spring.servlet.multipart.max-request-size`。那边由 Undertow 的 multipart
    解析器边解析边数，Python 这边没有等价物：starlette 的 `max_part_size` 只管普通表单字段，
    文件那一路直接写进 `SpooledTemporaryFile`，一个字节的上限都没有，而且 FastAPI 调
    `request.form()` 时不透传任何参数，配都配不进去。所以这一层得自己包。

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


def _safe_query(request: Request) -> dict[str, str] | None:
    """query 参数，敏感的盖掉。

    盖是必须的：浏览器的 EventSource 加不了请求头，SSE 建流的令牌只能走 query
    （`SSE_TOKEN_PARAM`），不盖就是把它写进每一行访问日志。
    """
    if not request.query_params:
        return None
    return {
        key: MASK if is_sensitive(key) else value for key, value in request.query_params.items()
    }

"""访问日志。

挂在请求 id 里面、请求体上限外面：截到的状态码要是客户端真实拿到的那个，413 也得记上。
"""

from __future__ import annotations

import time
from http import HTTPStatus

import structlog
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.clientip import client_ip
from app.core.redact import MASK, is_sensitive

logger = structlog.get_logger(__name__)

# SSE 的响应类型。这类响应的耗时是连接活了多久，不是处理有多慢。
_STREAM_CONTENT_TYPE = "text/event-stream"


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

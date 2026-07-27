"""拦截层：自定义 APIRoute，包住 endpoint 采集日志。

为什么不用中间件：中间件拿到的是流式 Response，读 body 得把流消费掉再重建；而且它跑在异常
处理器之后，异常已经被转成 500 响应，拿不到原始异常。自定义 Route 这两个问题都没有。

为什么不用 Depends：依赖在 endpoint **执行前**就结束了，看不到返回值、异常和耗时。
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from fastapi.routing import APIRoute
from starlette.requests import Request
from starlette.responses import Response

from app.config import get_settings
from app.core.exceptions import status_code_for
from app.core.operlog import payload
from app.core.operlog.decorator import get_log_meta
from app.core.operlog.recorder import get_recorder
from app.core.operlog.types import LogMeta, OperLogEvent, OperStatus

logger = logging.getLogger(__name__)

Handler = Callable[[Request], Coroutine[Any, Any, Response]]


class OperLogRoute(APIRoute):
    """给标了 @oper_log 的接口套一层采集逻辑，没标的原样返回、零开销。"""

    def get_route_handler(self) -> Handler:
        original = super().get_route_handler()
        meta = get_log_meta(self.endpoint)
        if meta is None:
            return original

        handler_name = f"{self.endpoint.__module__}.{self.endpoint.__qualname__}"

        async def operlog_handler(request: Request) -> Response:
            started = time.perf_counter()
            oper_time = datetime.now(UTC)
            body = await payload.read_body(request) if meta.save_request else None

            try:
                response = await original(request)
            except Exception as exc:
                _record(
                    request,
                    meta,
                    handler_name,
                    body,
                    started=started,
                    oper_time=oper_time,
                    response=None,
                    exc=exc,
                )
                raise  # 采集完原样抛出，异常处理交回 FastAPI

            _record(
                request,
                meta,
                handler_name,
                body,
                started=started,
                oper_time=oper_time,
                response=response,
                exc=None,
            )
            return response

        return operlog_handler


def _record(
    request: Request,
    meta: LogMeta,
    handler_name: str,
    body: bytes | None,
    *,
    started: float,
    oper_time: datetime,
    response: Response | None,
    exc: Exception | None,
) -> None:
    """组装事件并投递。这里出任何问题都只记一条 error，绝不影响接口本身。"""
    try:
        get_recorder().emit(
            _build_event(
                request,
                meta,
                handler_name,
                body,
                started=started,
                oper_time=oper_time,
                response=response,
                exc=exc,
            )
        )
    except Exception:
        logger.exception("采集操作日志失败：%s", handler_name)


def _build_event(
    request: Request,
    meta: LogMeta,
    handler_name: str,
    body: bytes | None,
    *,
    started: float,
    oper_time: datetime,
    response: Response | None,
    exc: Exception | None,
) -> OperLogEvent:
    status_code, error_msg = _resolve_outcome(response, exc)
    json_result = (
        payload.build_response_result(response, meta)
        if response is not None and meta.save_response
        else None
    )
    return OperLogEvent(
        title=meta.title,
        business_type=meta.business_type,
        status=OperStatus.SUCCESS if exc is None else OperStatus.FAIL,
        handler=handler_name,
        request_method=request.method,
        oper_url=payload.truncate(request.url.path, 255),
        oper_ip=client_ip(request),
        oper_name=oper_name(request),
        oper_param=payload.build_request_param(request, body, meta) if meta.save_request else None,
        json_result=json_result,
        error_msg=error_msg,
        status_code=status_code,
        cost_ms=int((time.perf_counter() - started) * 1000),
        oper_time=oper_time,
    )


def _resolve_outcome(response: Response | None, exc: Exception | None) -> tuple[int, str | None]:
    """异常发生在异常处理器之前，所以状态码要自己算出来，不能等响应。

    走 status_code_for 而不是一律记 500：注册过异常处理器的类型（如 redis 连不上会转成
    503）真实返回的不是 500，审计日志记错状态码比不记更误导人。
    error_msg 保留原始异常信息——那是给排查用的，和返回给客户端的通用文案是两回事。
    """
    if exc is None:
        return (response.status_code if response is not None else 200), None
    if isinstance(exc, HTTPException):
        return exc.status_code, payload.truncate(str(exc.detail))
    return status_code_for(exc), payload.truncate(f"{type(exc).__name__}: {exc}")


def client_ip(request: Request) -> str | None:
    """默认取直连地址。

    X-Forwarded-For 是客户端可以随便伪造的，只有确认前面挂了可信代理（并由它覆写该头）时，
    才应该把 OPER_LOG_TRUST_PROXY 打开——审计日志里一个能被伪造的 IP 比没有 IP 更糟。
    """
    if get_settings().oper_log_trust_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def oper_name(request: Request) -> str | None:
    """操作人。项目还没接认证，先从 request.state.user 读，取不到就留空。"""
    user = getattr(request.state, "user", None)
    if user is None:
        return None
    return getattr(user, "username", None) or str(user)

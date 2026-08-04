"""拦截层：自定义 APIRoute，包住 endpoint 采集日志。

为什么不用中间件：中间件拿到的是流式 Response，读 body 得把流消费掉再重建；而且它跑在异常
处理器之后，异常已经被转成 500 响应，拿不到原始异常。自定义 Route 这两个问题都没有。

不用 Depends 是因为依赖在 endpoint 执行前就结束了，看不到返回值、异常和耗时。
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.requests import Request
from starlette.responses import Response

from app.config import get_settings
from app.core.exceptions import status_code_for
from app.core.operlog import payload
from app.core.operlog.decorator import get_log_meta
from app.core.operlog.recorder import get_recorder
from app.core.operlog.types import LogMeta, OperLogEvent, OperStatus
from app.core.validation import VALIDATION_STATUS_CODE, validation_details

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
        operator_type=meta.operator_type,
        status=OperStatus.SUCCESS if exc is None else OperStatus.FAIL,
        tenant_id=oper_tenant_id(request),
        handler=handler_name,
        request_method=request.method,
        # 不在这里按列宽截断：列宽是落库那一侧的事，sink 自己会 _fit
        oper_url=request.url.path,
        oper_ip=client_ip(request),
        oper_name=oper_name(request),
        dept_name=oper_dept_name(request),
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
    error_msg 保留原始异常信息，那是给排查用的，和返回给客户端的通用文案是两回事。
    """
    if exc is None:
        return (response.status_code if response is not None else 200), None
    if isinstance(exc, RequestValidationError):
        # 校验失败不走映射表，status_code_for 会把客户端拿到的 422 记成 500。
        # error_msg 也不能用 str(exc)：它带着 pydantic 的 input，也就是用户提交的原值，
        # 密码在里面时会绕开 oper_param 的脱敏直接落库。
        return VALIDATION_STATUS_CODE, payload.truncate(payload.dumps(validation_details(exc)))
    if isinstance(exc, HTTPException):
        return exc.status_code, payload.truncate(str(exc.detail))
    return status_code_for(exc), payload.truncate(f"{type(exc).__name__}: {exc}")


def client_ip(request: Request) -> str | None:
    """默认取直连地址。

    X-Forwarded-For 是客户端可以随便伪造的，只有确认前面挂了可信代理（并由它覆写该头）时，
    才应该把 OPER_LOG_TRUST_PROXY 打开。审计日志里一个能被伪造的 IP 比没有 IP 更糟。
    """
    if get_settings().oper_log_trust_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def oper_name(request: Request) -> str | None:
    """操作人。从 request.state.user 读，取不到就留空。

    这个属性由认证模块的 `CurrentUserDep` 在解析令牌时放进去。所以规律很简单：**声明了
    "需要登录"的接口才有操作人**，匿名接口（登录、发码）记不出人，那是事实不是缺陷。
    core 不认识 AuthSession，只按鸭子类型取 username。
    """
    user = getattr(request.state, "user", None)
    if user is None:
        return None
    return getattr(user, "username", None) or str(user)


def oper_dept_name(request: Request) -> str | None:
    """操作人所在部门，来源同上。会话里存的是名字，这里不查库。"""
    user = getattr(request.state, "user", None)
    return getattr(user, "dept_name", None) if user is not None else None


def oper_tenant_id(request: Request) -> str | None:
    """这次操作属于哪个租户，来源同上。

    不从 `infra/db/tenant.py` 那个 ContextVar 取：core 不能 import infra，方向是反的。
    """
    user = getattr(request.state, "user", None)
    return getattr(user, "tenant_id", None) if user is not None else None

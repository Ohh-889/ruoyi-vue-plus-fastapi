"""接口层：把 `app.core.exceptions` 登记的异常转成 HTTP 响应。

分工：core 那边决定「这类异常对外是什么状态码、什么文案」，这里只负责按它构造响应、
补 Retry-After、并把完整异常写进日志。

响应体沿用 FastAPI 的 `{"detail": ...}` 形状，和 `HTTPException` 保持一致——这个骨架
目前没有统一的 `{code, msg, data}` 信封，不在异常处理里单独发明一个。
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.requests import Request

from app.core.exceptions import ERROR_MAPPINGS, ErrorMapping, resolve_error_mapping

logger = logging.getLogger(__name__)


async def handle_mapped_error(request: Request, exc: Exception) -> JSONResponse:
    """已登记的异常统一走这里。"""
    mapping = resolve_error_mapping(exc)
    if mapping is None:  # pragma: no cover - 只有注册表和映射表不同步时才可能发生
        raise exc

    _log(request, exc, mapping)

    return JSONResponse(
        status_code=mapping.status_code,
        content={"detail": mapping.message},
        headers=_headers(mapping),
    )


def _log(request: Request, exc: Exception, mapping: ErrorMapping) -> None:
    """按状态码分级：**4xx 不打堆栈。**

    5xx 是服务端出了问题，没有堆栈基本等于没有日志。而 4xx 是预期内的结果——"订单不存在"、
    "已支付不能取消"每天都会发生几千次，给它们打堆栈只会把真正的故障淹没在噪音里。
    客户端始终只拿得到 mapping.message，异常原文（可能带内网地址、单号）只留在日志里。
    """
    if mapping.status_code >= 500:
        logger.exception("%s %s 处理失败：%s", request.method, request.url.path, type(exc).__name__)
    else:
        logger.info(
            "%s %s 被拒绝（%d）：%s", request.method, request.url.path, mapping.status_code, exc
        )


def _headers(mapping: ErrorMapping) -> dict[str, str] | None:
    if mapping.retry_after is None:
        return None
    return {"Retry-After": str(mapping.retry_after)}


def register_exception_handlers(app: FastAPI) -> None:
    """把映射表里的每个异常类都注册上。

    starlette 查处理器时会沿异常的 MRO 找最具体的那个，所以父子类同时注册没问题
    （`LockNotOwnedError` 会命中 `LockError`，而不是更泛的 `RedisError`）。
    """
    for exc_type in ERROR_MAPPINGS:
        app.add_exception_handler(exc_type, handle_mapped_error)

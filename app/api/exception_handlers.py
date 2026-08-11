"""把异常转成统一信封 {code, msg, data} 的 HTTP 响应。

core 那边决定这类异常对外是什么状态码、什么文案、什么业务码，这里按它构造响应、
补 Retry-After、把完整异常写进日志。

四个来源都要盖住，否则"统一响应"是假的：

- app.core.exceptions 登记的技术和领域异常，走映射表
- HTTPException，包括 FastAPI 自己抛的 404 / 405 和业务里手抛的
- RequestValidationError，入参校验失败，默认返回 {"detail": [...]}，前端认不出来
- 没登记过的异常，也就是漏网的 bug

漏掉中间两个，前端就会在最常走的两条路径（打错 URL、表单填错）上拿到另一种形状，
调用方只能按最差情况写兼容代码。

漏掉第四个的代价出现在最要命的时候：服务真崩了，客户端拿到的是 starlette 那句纯文本
Internal Server Error，前端拦截器解析不出 code，弹给用户的是"网络异常"。担心兜底会把 bug
藏起来是多余的，starlette 的 ServerErrorMiddleware 在调完处理器、把响应发出去之后仍然会
重新抛出异常，uvicorn 照常打栈、APM 照常上报。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

import structlog
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.requests import Request

from app.core.exceptions import (
    DEFAULT_STATUS_CODE,
    ERROR_MAPPINGS,
    ErrorMapping,
    public_message_for,
    resolve_error_mapping,
    retry_after_for,
)
from app.core.requestid import REQUEST_ID_HEADER, get_request_id
from app.core.response import R
from app.core.validation import VALIDATION_STATUS_CODE, validation_details

logger = structlog.get_logger(__name__)

# 入参校验失败对外的固定文案。具体哪个字段错了放在 data 里，不拼进这句。
VALIDATION_MESSAGE = "参数校验失败"

# 没登记过的异常对外的固定文案。和映射表里 500 那条一致：调用方分不出也不需要分出
# 是哪一类内部错误，能分出来的信息都在日志里。
UNEXPECTED_MESSAGE = "服务内部错误"


async def handle_mapped_error(request: Request, exc: Exception) -> JSONResponse:
    """已登记的异常统一走这里。"""
    mapping = resolve_error_mapping(exc)
    if mapping is None:  # pragma: no cover - 只有注册表和映射表不同步时才可能发生
        raise exc

    _log(request, exc, mapping)

    return _envelope(
        mapping.status_code,
        mapping.business_code,
        public_message_for(exc, mapping),
        headers=_headers(exc, mapping),
    )


async def handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    """HTTPException 也要套信封。

    detail 原样当 msg 用，业务里 raise HTTPException(403, "无权限") 写的就是给人看的话。
    框架自己抛的 404 / 405 detail 是英文短语（"Not Found"），这里不翻译：真正会被用户看到
    的 4xx 应该走领域异常和模块自己的映射表，能走到框架默认分支的基本是调用方 URL 拼错。
    """
    http_exc = cast(HTTPException, exc)
    # detail 允许是任意对象（dict/list），直接塞进 msg 会把 Python 的 repr 弹到用户脸上
    msg = http_exc.detail if isinstance(http_exc.detail, str) else "请求处理失败"

    if http_exc.status_code >= 500:
        _bind(request).exception("请求处理失败")
    else:
        _bind(request).info("请求被拒绝", status_code=http_exc.status_code, reason=msg)

    return _envelope(
        http_exc.status_code,
        str(http_exc.status_code),
        msg,
        headers=http_exc.headers,
    )


async def handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    """入参校验失败转成 422 信封，字段级错误放 data 里让前端能标红。

    这里可以把细节返回给客户端，它描述的是调用方自己传错了哪个字段，不像 redis 的报错
    那样带内网地址。细节怎么提取、为什么不能带 input，见 `app.core.validation`。
    """
    details = validation_details(cast(RequestValidationError, exc))

    _bind(request).info("参数校验失败", details=details)

    return _envelope(
        VALIDATION_STATUS_CODE, str(VALIDATION_STATUS_CODE), VALIDATION_MESSAGE, data=details
    )


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """没登记过的异常，全栈进日志，对外只给一句通用话。

    走到这里的要么是漏网的 bug，要么是没登记的第三方异常，两者的原文都不该给客户端看见。
    """
    _bind(request).exception("未处理异常")

    return _envelope(DEFAULT_STATUS_CODE, str(DEFAULT_STATUS_CODE), UNEXPECTED_MESSAGE)


def _bind(request: Request) -> structlog.stdlib.BoundLogger:
    """每条异常日志都要说清是哪个接口出的事。"""
    return logger.bind(method=request.method, path=request.url.path)


def _envelope(
    status_code: int,
    code: str,
    msg: str,
    *,
    data: Any = None,
    # 收 Mapping 不收 dict：HTTPException.headers 就是 Mapping，调用方给什么映射都行
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """异常处理器是唯一允许调 R.fail 的地方。"""
    return JSONResponse(
        status_code=status_code,
        content=R.fail(code, msg, data).model_dump(mode="json"),
        headers=_with_request_id(headers),
    )


def _with_request_id(headers: Mapping[str, str] | None) -> Mapping[str, str] | None:
    """把请求 id 带回给调用方，让报障的人贴一个头就能定位到日志。

    正常响应那个头是中间件加的，未处理异常的响应绕开了中间件（starlette 在更外层把它发出去），
    只有在这里加才带得上，而那恰好是最需要它的一次。
    """
    request_id = get_request_id()
    if request_id is None:
        return headers
    return {**(headers or {}), REQUEST_ID_HEADER: request_id}


def _log(request: Request, exc: Exception, mapping: ErrorMapping) -> None:
    """按状态码分级，4xx 不打堆栈。

    5xx 是服务端出了问题，没有堆栈基本等于没有日志。4xx 是预期内的结果，"订单不存在"、
    "已支付不能取消"每天都会发生几千次，给它们打堆栈只会把真正的故障淹没在噪音里。
    客户端始终只拿得到 mapping.message，异常原文可能带内网地址和单号，只留在日志里。
    """
    if mapping.status_code >= 500:
        _bind(request).exception("请求处理失败", error=type(exc).__name__)
    else:
        _bind(request).info("请求被拒绝", status_code=mapping.status_code, reason=str(exc))


def _headers(exc: Exception, mapping: ErrorMapping) -> dict[str, str] | None:
    retry_after = retry_after_for(exc, mapping)
    if retry_after is None:
        return None
    return {"Retry-After": str(retry_after)}


def register_exception_handlers(app: FastAPI) -> None:
    """把映射表里的每个异常类都注册上，再接管框架自带的两类响应。

    starlette 查处理器时沿异常的 MRO 找最具体的那个，所以父子类同时注册没问题：
    LockNotOwnedError 会命中 LockError，而不是更泛的 RedisError。

    注册 starlette.exceptions.HTTPException 而不是 fastapi 的同名类。后者是前者的子类，
    注册父类才能连带盖住框架内部 404 / 405 直接抛的那些。

    Exception 那条不进上面那张表，starlette 把它单独交给最外层的 ServerErrorMiddleware。
    注意 APP_DEBUG=true 时那一层会绕过处理器直接回 traceback 页面，生产环境必须关掉。
    """
    for exc_type in ERROR_MAPPINGS:
        app.add_exception_handler(exc_type, handle_mapped_error)
    app.add_exception_handler(HTTPException, handle_http_exception)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(Exception, handle_unexpected_error)

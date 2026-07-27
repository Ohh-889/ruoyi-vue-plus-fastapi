"""接口层：把异常转成统一信封 `{code, msg, data}` 的 HTTP 响应。

分工：core 那边决定「这类异常对外是什么状态码、什么文案、什么业务码」，这里只负责按它构造
响应、补 `Retry-After`、并把完整异常写进日志。

**三个来源都要盖住，否则"统一响应"是假的**：

- `app.core.exceptions` 登记的技术/领域异常 —— 走映射表；
- `HTTPException` —— FastAPI 自己抛的（404 路由不存在、405 方法不对）和业务里手抛的；
- `RequestValidationError` —— 入参校验失败，默认返回 `{"detail": [...]}`，前端认不出来。

漏掉后两个，前端就会在最常走的两条路径（打错 URL、表单填错）上拿到另一种形状，
"统一"退化成"大部分统一"，而调用方只能按最差情况写兼容代码。

**没登记的异常仍然不兜底**，照常往上抛（README「异常映射」一节有说明）：把未知异常静默
转成一个漂亮的 500 信封，等于把真正的 bug 藏进正常响应里。这条比响应体形状统一更重要。
"""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any, cast

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.requests import Request

from app.core.exceptions import ERROR_MAPPINGS, ErrorMapping, resolve_error_mapping
from app.core.response import R

logger = logging.getLogger(__name__)

#: 入参校验失败对外的固定文案。具体哪个字段错了放在 data 里，不拼进这句。
VALIDATION_MESSAGE = "参数校验失败"


async def handle_mapped_error(request: Request, exc: Exception) -> JSONResponse:
    """已登记的异常统一走这里。"""
    mapping = resolve_error_mapping(exc)
    if mapping is None:  # pragma: no cover - 只有注册表和映射表不同步时才可能发生
        raise exc

    _log(request, exc, mapping)

    return _envelope(
        mapping.status_code,
        mapping.business_code,
        mapping.message,
        headers=_headers(mapping),
    )


async def handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    """`HTTPException` 也要套信封。

    detail 原样当 msg 用：业务里 `raise HTTPException(403, "无权限")` 写的就是给人看的话。
    框架自己抛的 404/405 detail 是英文的 HTTP 短语（"Not Found"），这里不做翻译——
    真正会被用户看到的 4xx 应该走领域异常 + `api/errors.py` 的映射，那里文案是自己写的；
    能走到框架默认分支的基本是调用方 URL 拼错，给它加一层中文表并不会让谁更好过。
    """
    http_exc = cast(HTTPException, exc)
    # detail 允许是任意对象（dict/list），直接塞进 msg 会把 Python 的 repr 弹到用户脸上
    msg = http_exc.detail if isinstance(http_exc.detail, str) else "请求处理失败"

    if http_exc.status_code >= 500:
        logger.exception("%s %s 处理失败", request.method, request.url.path)
    else:
        logger.info(
            "%s %s 被拒绝（%d）：%s", request.method, request.url.path, http_exc.status_code, msg
        )

    return _envelope(
        http_exc.status_code,
        str(http_exc.status_code),
        msg,
        headers=http_exc.headers,
    )


async def handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    """入参校验失败 → 422 信封，字段级错误放 data 里让前端能标红。

    **这里可以把细节返回给客户端**，和 3.3 节"对外文案不带异常信息"不冲突：它描述的是调用方
    自己传错了哪个字段，不像 redis 的报错那样带内网地址。

    但**只取 loc / msg / type，绝不带 input**——pydantic 的原始错误里 input 是用户传来的
    原值，请求体里躺着 password 时会被原样回显（还会进前端的错误日志）。
    """
    details = [
        {
            "field": ".".join(str(part) for part in error["loc"]),
            "msg": error["msg"],
            "type": error["type"],
        }
        for error in cast(RequestValidationError, exc).errors()
    ]

    logger.info("%s %s 参数校验失败：%s", request.method, request.url.path, details)

    status = HTTPStatus.UNPROCESSABLE_ENTITY
    return _envelope(status, str(status), VALIDATION_MESSAGE, data=details)


def _envelope(
    status_code: int,
    code: str,
    msg: str,
    *,
    data: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """异常处理器是唯一允许调 `R.fail` 的地方（见 `core/response.py` 的说明）。"""
    return JSONResponse(
        status_code=status_code,
        content=R.fail(code, msg, data).model_dump(mode="json"),
        headers=headers,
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
    """把映射表里的每个异常类都注册上，再接管框架自带的两类响应。

    starlette 查处理器时会沿异常的 MRO 找最具体的那个，所以父子类同时注册没问题
    （`LockNotOwnedError` 会命中 `LockError`，而不是更泛的 `RedisError`）。

    注册 `starlette.exceptions.HTTPException` 而不是 fastapi 的同名类：后者是前者的子类，
    注册父类才能连带盖住框架内部（404/405）直接抛的那些。
    """
    for exc_type in ERROR_MAPPINGS:
        app.add_exception_handler(exc_type, handle_mapped_error)
    app.add_exception_handler(HTTPException, handle_http_exception)
    app.add_exception_handler(RequestValidationError, handle_validation_error)

"""入参校验失败的细节提取。

异常处理器要拿它返回给前端标红，操作日志要拿它记 error_msg。两边各写一份的话，其中一边
迟早会图省事直接用 `str(exc)`，所以收在这里，core 也不会被 api 反向依赖。

只取 loc / msg / type，绝不带 input：pydantic 原始错误里的 input 是用户提交的原值，请求体
里躺着 password 时会被原样带出去，而 `str(RequestValidationError)` 恰好就把它拼进去了。
"""

from __future__ import annotations

from http import HTTPStatus

from fastapi.exceptions import RequestValidationError

VALIDATION_STATUS_CODE = HTTPStatus.UNPROCESSABLE_ENTITY


def validation_details(exc: RequestValidationError) -> list[dict[str, str]]:
    """把 pydantic 的错误列表转成 {field, msg, type}。"""
    return [
        {
            "field": ".".join(str(part) for part in error["loc"]),
            "msg": error["msg"],
            "type": error["type"],
        }
        for error in exc.errors()
    ]

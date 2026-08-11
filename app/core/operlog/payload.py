"""请求/响应内容的提取、脱敏和截断。

原则：只记录能解析成键值对的 body。脱敏是按 key 名做的，非结构化的 body 没有 key 可
认，记下去等于把可能的密码原样落库，所以宁可丢掉也不记。

敏感字段的判断和掩码在 `app.core.redact`，访问日志中间件也用那一份。
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs

from starlette.requests import Request
from starlette.responses import Response

from app.core.operlog.types import LogMeta
from app.core.redact import scrub

# 单个字段落库前的长度上限，防止某个接口返回大列表把日志表撑爆。
MAX_TEXT_LENGTH = 3800
# 超过这个大小的 body 不读，避免把大文件整个拉进内存。
MAX_BODY_BYTES = 64 * 1024

SKIPPED = "<已跳过>"

_FORM_CONTENT_TYPE = "application/x-www-form-urlencoded"
# 文件上传一律不记 body。
_SKIP_CONTENT_TYPES = ("multipart/form-data", "application/octet-stream")


def truncate(text: str, limit: int = MAX_TEXT_LENGTH) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}…(共 {len(text)} 字符)"


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


async def read_body(request: Request) -> bytes | None:
    """读请求体，返回 None 表示这次不该记录（文件上传或 body 过大）。

    Starlette 会把结果缓存在 request 上，所以 endpoint 后面还能正常再读一次。
    """
    content_type = request.headers.get("content-type", "")
    if content_type.startswith(_SKIP_CONTENT_TYPES):
        return None

    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > MAX_BODY_BYTES:
                return None
        except ValueError:
            return None

    body = await request.body()
    return None if len(body) > MAX_BODY_BYTES else body


def _parse_body(body: bytes, content_type: str) -> Any:
    """把 body 解析成可脱敏的结构，认不出来就返回 SKIPPED。"""
    if not body:
        return None
    if content_type.startswith(_FORM_CONTENT_TYPE):
        try:
            parsed = parse_qs(body.decode())
        except UnicodeDecodeError:
            return SKIPPED
        # parse_qs 的值都是 list，单值的摊平回去，日志里更好读
        return {key: values[0] if len(values) == 1 else values for key, values in parsed.items()}
    try:
        decoded = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return SKIPPED
    return decoded


def build_request_param(request: Request, body: bytes | None, meta: LogMeta) -> str | None:
    """把 query 和 body 合成一段脱敏后的 JSON 文本。"""
    payload: dict[str, Any] = {}
    if request.query_params:
        payload["query"] = dict(request.query_params)
    if body is None:
        payload["body"] = SKIPPED
    else:
        parsed = _parse_body(body, request.headers.get("content-type", ""))
        if parsed is not None:
            payload["body"] = parsed
    if not payload:
        return None
    return truncate(dumps(scrub(payload, meta.exclude_params)))


def build_response_result(response: Response, meta: LogMeta) -> str | None:
    """只记 JSON 响应；StreamingResponse 之类没有 body 属性，直接跳过。"""
    body = getattr(response, "body", None)
    if not body:
        return None
    try:
        parsed = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None
    return truncate(dumps(scrub(parsed, meta.exclude_params)))

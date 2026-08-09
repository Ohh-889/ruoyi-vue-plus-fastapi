"""当前请求的 id，用来把同一个请求的日志串起来。

一次请求的日志散在几十行里，没有这个字段就只能按时间戳肉眼拼，并发一上来就拼不出来了。

放 ContextVar 的理由和当前租户一样：日志调用点散在 service、repository、infra 各层，
靠参数传要改掉所有函数签名。

补字段走 structlog 处理器，装在共享链上，我们自己的日志和第三方库的日志都会带上它。
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from uuid import uuid4

from structlog.typing import EventDict, WrappedLogger

from app.config import get_settings

# 响应头和入站头共用这个名字。前端报错时把它贴过来，就能直接在日志里捞出那一次请求。
REQUEST_ID_HEADER = "X-Request-ID"

# 不在请求里打的日志（启动期、后台任务）显示这个。留空的话日志列会错位，一眼看不出
# 这行本来就不属于任何请求。
NO_REQUEST_ID = "-"

# 入站头只接受这个形状。它会被原样写进每一行日志，放行换行符等于让调用方伪造日志行。
_SAFE_REQUEST_ID = re.compile(r"\A[A-Za-z0-9._-]{1,64}\Z")

_current_request_id: ContextVar[str | None] = ContextVar("current_request_id", default=None)


def get_request_id() -> str | None:
    """当前调用链在处理哪个请求，不在请求里返回 None。"""
    return _current_request_id.get()


def set_request_id(request_id: str) -> None:
    """请求入口用。

    不复位：每个请求跑在自己的 task 上，上下文跟着 task 一起销毁。复位还会让最外层的未处理
    异常处理器读不到 id，而那正是最需要拿它去翻日志的一次。
    """
    _current_request_id.set(request_id)


def new_request_id() -> str:
    """给这次请求发一个 id。

    32 位十六进制，和 W3C traceparent 的 trace-id 同宽，将来接链路追踪可以直接换成上游那个。
    """
    return uuid4().hex


def resolve_request_id(inbound: str | None) -> str:
    """这次请求用哪个 id：认调用方带来的，还是自己发一个。

    只有确认前面挂了会覆写它的可信代理（`TRUST_PROXY`）才认入站头，理由和取客户端 IP 一样：
    这个头谁都能伪造，认了它别人就能把自己的日志混进另一次请求的 id 底下，把排查带偏。
    """
    if inbound is not None and get_settings().trust_proxy and _SAFE_REQUEST_ID.match(inbound):
        return inbound
    return new_request_id()


def add_request_id(_logger: WrappedLogger, _method_name: str, event_dict: EventDict) -> EventDict:
    """structlog 处理器：把当前请求 id 并进这条日志。

    不用 structlog 自己的 `bind_contextvars` / `merge_contextvars`，那样 id 会有两个存放处，
    而响应头还得从这边这个 ContextVar 取，两处迟早对不上。
    """
    event_dict["request_id"] = get_request_id() or NO_REQUEST_ID
    return event_dict

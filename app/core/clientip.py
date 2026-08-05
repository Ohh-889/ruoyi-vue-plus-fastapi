"""这次请求是从哪个 IP 打过来的。

放 core 是因为操作日志、登录日志和接口限流都要它，而模块之间不能互相 import 对方的内部
文件。它不碰 IO，也没有业务概念，只是从请求上读一个事实。

只有一个取法，不给调用方选：限流按 IP 分桶、审计日志记 IP，两边对"这个请求来自哪里"的
答案必须一样，否则出事时日志里的 IP 和被限住的 IP 对不上，查起来是两套事实。
"""

from __future__ import annotations

from starlette.requests import Request

from app.config import get_settings


def client_ip(request: Request) -> str | None:
    """默认取直连地址。

    X-Forwarded-For 是客户端可以随便伪造的，只有确认前面挂了可信代理（并由它覆写该头）时，
    才应该把 TRUST_PROXY 打开。审计日志里一个能被伪造的 IP 比没有 IP 更糟。

    对限流来说后果更直接：开着 TRUST_PROXY 却没有可信代理，攻击者每次换一个伪造的头值
    就是一个"新 IP"，按 IP 限流等于没开。
    """
    if get_settings().trust_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None

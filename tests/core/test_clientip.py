"""取客户端 IP。

这个函数同时喂给审计日志和按 IP 的限流，信不信代理头那个分支错一次两边一起错，
所以两个方向都要盯着。
"""

from __future__ import annotations

import pytest
from starlette.requests import Request

from app.config import get_settings
from app.core.clientip import client_ip

DIRECT = "10.0.0.1"
FORWARDED = "203.0.113.7"


def make_request(
    headers: dict[str, str] | None = None, client: tuple[str, int] | None = (DIRECT, 51000)
) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
            "client": client,
        }
    )


@pytest.fixture
def trusting_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "trust_proxy", True)


def test_the_direct_address_is_used_by_default() -> None:
    assert client_ip(make_request()) == DIRECT


def test_a_forged_header_is_ignored_while_the_proxy_is_not_trusted() -> None:
    """默认不信：没挂可信代理时，谁都能在头里写一个 IP，按它限流等于没限。"""
    request = make_request({"x-forwarded-for": FORWARDED})

    assert client_ip(request) == DIRECT


def test_the_header_is_used_once_the_proxy_is_trusted(trusting_proxy: None) -> None:
    request = make_request({"x-forwarded-for": FORWARDED})

    assert client_ip(request) == FORWARDED


def test_the_leftmost_hop_is_the_client(trusting_proxy: None) -> None:
    """一串代理时最左边那个才是客户端，后面几个是链路上的代理自己。"""
    request = make_request({"x-forwarded-for": f"{FORWARDED}, 198.51.100.2, 198.51.100.3"})

    assert client_ip(request) == FORWARDED


def test_a_trusted_proxy_without_the_header_falls_back_to_the_direct_address(
    trusting_proxy: None,
) -> None:
    assert client_ip(make_request()) == DIRECT


def test_a_request_without_a_peer_has_no_ip() -> None:
    """拿不到直连地址时给 None，不编一个占位串——调用方各自决定怎么处理。"""
    assert client_ip(make_request(client=None)) is None

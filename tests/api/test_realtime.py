"""握手取参的测试。

WebSocket 和 SSE 共用这一份取参，两边的路由测试各自验的是"认证失败怎么告诉前端"，取参本身
在这里验。

重点是两件容易回归的事：剥完为空必须给 None（否则路由那句 `if token is None` 会放行一个空
令牌），以及标准写法下和普通接口那条路（`HTTPBearer`）逐字一致 —— 这两份曾经各拆各的，分叉过。
"""

from __future__ import annotations

import pytest
from fastapi.security.utils import get_authorization_scheme_param
from starlette.requests import Request

from app.api.realtime import Handshake, credential, header_or_query


def a_handshake(headers: dict[str, str] | None = None, query: str = "") -> Handshake:
    """造一个只有 headers 和 query_params 的握手连接，`credential` 用到的就这两样。"""
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "headers": raw_headers, "query_string": query.encode()})


def http_side(raw: str | None) -> str | None:
    """照抄 `HTTPBearer.__call__` 的判断，代表普通接口那条路取到的令牌。"""
    scheme, credentials = get_authorization_scheme_param(raw)
    if not (raw and scheme and credentials):
        return None
    if scheme.lower() != "bearer":
        return None
    return credentials


class Test取参来源:
    def test_请求头优先于查询参数(self) -> None:
        """两者同名。非浏览器客户端两种都能设，得有个确定的先后。"""
        connection = a_handshake(
            {"Authorization": "Bearer from-header"}, "Authorization=from-query"
        )

        assert credential(connection, "Authorization") == "from-header"

    def test_没有请求头时回落到查询参数(self) -> None:
        """浏览器的 WebSocket 和 EventSource 都不让设请求头，只有这条路。"""
        connection = a_handshake(query="Authorization=from-query")

        assert credential(connection, "Authorization") == "from-query"

    def test_参数名区分大小写(self) -> None:
        """查询参数不像请求头那样大小写不敏感，前端用哪种写法配置里就得填哪种。"""
        connection = a_handshake(query="clientid=pc")

        assert header_or_query(connection, "clientid") == "pc"
        assert header_or_query(connection, "clientId") is None


class Test剥出令牌串:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Bearer abc", "abc"),
            # scheme 大小写不敏感，照 RFC 6750
            ("bearer abc", "abc"),
            ("BEARER abc", "abc"),
            # 查询参数里的常见写法：没有 scheme，整串就是令牌
            ("abc", "abc"),
            ("  abc  ", "abc"),
            # 令牌本身带空格不该发生，但不由这一层判，原样交给 AuthService
            ("Bearer a b", "a b"),
        ],
    )
    def test_两种写法都收(self, raw: str, expected: str) -> None:
        assert credential(a_handshake({"Authorization": raw}), "Authorization") == expected

    def test_别的_scheme_整串当令牌交给下游判(self) -> None:
        """这一层只剥壳。提前否掉只会让失败原因变成"格式不对"而不是真实原因。"""
        connection = a_handshake({"Authorization": "Basic dXNlcjpwYXNz"})

        assert credential(connection, "Authorization") == "Basic dXNlcjpwYXNz"


class Test取不到令牌:
    @pytest.mark.parametrize("raw", ["", "   ", "Bearer", "Bearer ", "Bearer    "])
    def test_剥完为空给_None_而不是空串(self, raw: str) -> None:
        """回空串的话，路由那句 `if token is None` 会放行，空令牌一路走到会话查询。"""
        assert credential(a_handshake({"Authorization": raw}), "Authorization") is None

    def test_两处都没有时给_None(self) -> None:
        assert credential(a_handshake(), "Authorization") is None


@pytest.mark.parametrize(
    "raw",
    [
        "Bearer abc",
        "bearer abc",
        # 多余空格：两边分头实现时这里曾经分叉，HTTP 侧给 "abc"，握手侧给 " abc"
        "Bearer  abc",
        "Bearer a b",
        "Bearer",
        "Bearer ",
        "",
    ],
)
def test_标准写法下和_HTTP_侧逐字一致(raw: str) -> None:
    assert credential(a_handshake({"Authorization": raw}), "Authorization") == http_side(raw)

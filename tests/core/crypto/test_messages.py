from starlette.requests import Request
from starlette.responses import JSONResponse

from app.core.crypto.messages import replace_request_body, replace_response_body


def build_request(headers: list[tuple[bytes, bytes]]) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/login",
            "query_string": b"",
            "headers": headers,
        }
    )


class TestReplaceRequestBody:
    async def test_new_body_is_what_the_endpoint_reads(self) -> None:
        request = build_request([(b"content-type", b"text/plain"), (b"content-length", b"4")])

        replaced = replace_request_body(request, b'{"a":1}', content_type="application/json")

        assert await replaced.body() == b'{"a":1}'

    async def test_content_headers_follow_the_new_body(self) -> None:
        """content-type 不改，FastAPI 会照客户端声明的类型去解析已经换掉的 body。"""
        request = build_request([(b"content-type", b"text/plain"), (b"content-length", b"4")])

        replaced = replace_request_body(request, b'{"a":1}', content_type="application/json")

        assert replaced.headers["content-type"] == "application/json"
        assert replaced.headers["content-length"] == "7"

    async def test_other_headers_are_carried_over(self) -> None:
        """认证和 trace 头丢了，后面的鉴权和链路追踪就全断了。"""
        request = build_request(
            [(b"content-type", b"text/plain"), (b"authorization", b"Bearer t"), (b"x-trace", b"9")]
        )

        replaced = replace_request_body(request, b"{}", content_type="application/json")

        assert replaced.headers["authorization"] == "Bearer t"
        assert replaced.headers["x-trace"] == "9"

    async def test_original_headers_are_not_mutated(self) -> None:
        """scope 是浅拷贝的，头列表得换一份新的，不然改到了调用方手里那个。"""
        headers: list[tuple[bytes, bytes]] = [(b"content-length", b"4")]
        request = build_request(headers)

        replace_request_body(request, b"{}", content_type="application/json")

        assert headers == [(b"content-length", b"4")]


class TestReplaceResponseBody:
    def test_body_and_content_type_are_replaced(self) -> None:
        original = JSONResponse({"ok": True})

        replaced = replace_response_body(original, b"ciphertext", media_type="text/plain")

        assert replaced.body == b"ciphertext"
        assert replaced.headers["content-type"] == "text/plain; charset=utf-8"
        assert replaced.headers["content-length"] == "10"

    def test_status_code_is_kept(self) -> None:
        original = JSONResponse({"msg": "no"}, status_code=403)

        replaced = replace_response_body(original, b"x", media_type="text/plain")

        assert replaced.status_code == 403

    def test_business_headers_are_kept(self) -> None:
        """Set-Cookie / Retry-After 是上游按业务语义设的，丢掉会真出问题。"""
        original = JSONResponse({}, headers={"Retry-After": "5", "X-Request-Id": "abc"})

        replaced = replace_response_body(original, b"x", media_type="text/plain")

        assert replaced.headers["retry-after"] == "5"
        assert replaced.headers["x-request-id"] == "abc"

    def test_extra_headers_are_added(self) -> None:
        original = JSONResponse({})

        replaced = replace_response_body(
            original, b"x", media_type="text/plain", extra_headers={"X-Encrypt-Key": "k"}
        )

        assert replaced.headers["x-encrypt-key"] == "k"

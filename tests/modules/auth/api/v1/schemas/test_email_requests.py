"""发码和登录两个请求体怎么处理用户填的邮箱。

放在一起测是因为它们必须得出同一个值：验证码在 redis 里按地址存，账号也按地址查，两边差
一个大写字母就是"信收到了，码却说已失效"。
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.modules.auth.api.v1.schemas import EmailCodeRequest, EmailLoginRequest

PC_CLIENT_ID = "e5cd7e4891bf95d1d19206ce24a7b32e"


def a_login(email: str) -> EmailLoginRequest:
    return EmailLoginRequest.model_validate(
        {
            "grantType": "email",
            "clientId": PC_CLIENT_ID,
            "email": email,
            "emailCode": "123456",
        }
    )


@pytest.mark.parametrize("raw", ["Alice@Example.COM", "  alice@example.com  "])
def test_the_login_body_normalizes_the_address(raw: str) -> None:
    assert a_login(raw).email == "alice@example.com"


@pytest.mark.parametrize("raw", ["Alice@Example.COM", "  alice@example.com  "])
def test_the_code_request_normalizes_the_address(raw: str) -> None:
    assert EmailCodeRequest.model_validate({"email": raw}).email == "alice@example.com"


def test_both_bodies_agree_on_what_the_same_input_becomes() -> None:
    """两边分头改一个，症状是发得出信却登不进来，而且只在某些大小写上复现。"""
    raw = " Alice@Example.COM "

    assert a_login(raw).email == EmailCodeRequest.model_validate({"email": raw}).email


def test_the_normalized_address_still_reaches_the_credentials() -> None:
    """规范化要落到用例真正拿到的那个值上，停在请求体上等于没做。"""
    assert a_login("Alice@Example.COM").to_credentials().email == "alice@example.com"


def test_a_blank_address_is_still_refused() -> None:
    """空串规范化成 None，而这两个接口的邮箱是必填的，不能因此变成可以不填。"""
    with pytest.raises(ValidationError):
        EmailCodeRequest.model_validate({"email": "   "})


def test_a_malformed_address_is_still_refused() -> None:
    """规范化跑在 pattern 之前，别把它变成一条绕过校验的路。"""
    with pytest.raises(ValidationError):
        a_login("NOT AN ADDRESS")

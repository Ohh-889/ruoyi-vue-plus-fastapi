"""腾讯云通道：请求长什么样、签名的形状、两层响应里的错误怎么翻译。

全程走 httpx.MockTransport，不打网络也不需要腾讯云账号。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from app.infra.sms import (
    SmsConfig,
    SmsConfigError,
    SmsDeliveryError,
    SmsMessage,
    SmsMessageError,
    SmsQuotaExceeded,
    TencentTransport,
)

from .conftest import PHONE, SIGN_NAME, TEMPLATE_ID

OK_RESPONSE: dict[str, Any] = {
    "Response": {
        "SendStatusSet": [{"Code": "Ok", "Message": "send success", "SerialNo": "2019:123"}],
        "RequestId": "req-1",
    }
}


def error_response(code: str) -> dict[str, Any]:
    """鉴权、参数这类错误走外层 Error，整个请求都没被受理。"""
    return {"Response": {"Error": {"Code": code, "Message": "出错了"}, "RequestId": "req-1"}}


def status_response(code: str) -> dict[str, Any]:
    """请求受理了，但这个号码没发出去。HTTP 仍然是 200。"""
    return {
        "Response": {
            "SendStatusSet": [{"Code": code, "Message": "出错了", "SerialNo": ""}],
            "RequestId": "req-1",
        }
    }


def transport_for(
    payload: dict[str, Any],
    *,
    status_code: int = 200,
    seen: list[httpx.Request] | None = None,
) -> TencentTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status_code, json=payload)

    return _transport(handler)


def _transport(handler: Callable[[httpx.Request], httpx.Response]) -> TencentTransport:
    config = SmsConfig(
        provider="tencent",
        sign_name=SIGN_NAME,
        access_key_id="ak",
        access_key_secret="sk",
        sdk_app_id="1400000000",
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return TencentTransport(config, client=client)


@pytest.fixture
def message() -> SmsMessage:
    return SmsMessage(
        phone=PHONE, template_id=TEMPLATE_ID, params={"code": "123456"}, sign_name=SIGN_NAME
    )


# --- 请求 ---------------------------------------------------------------------


async def test_the_receipt_is_the_serial_number(message: SmsMessage) -> None:
    """SerialNo 才能在控制台查到这条短信，RequestId 只标识这次 API 调用。"""
    assert await transport_for(OK_RESPONSE).send(message) == "2019:123"


async def test_the_number_carries_the_country_code(message: SmsMessage) -> None:
    """腾讯云收 E.164，裸 11 位号会被判成参数错误。"""
    seen: list[httpx.Request] = []

    await transport_for(OK_RESPONSE, seen=seen).send(message)

    assert '"PhoneNumberSet": ["+8613800138000"]' in seen[0].content.decode()


async def test_the_params_are_sent_as_an_ordered_array(message: SmsMessage) -> None:
    """腾讯云的模板按 {1} {2} 取值，变量名根本不传，所以顺序就是契约。"""
    seen: list[httpx.Request] = []
    ordered = SmsMessage(
        phone=PHONE,
        template_id=TEMPLATE_ID,
        params={"code": "123456", "minutes": "5"},
        sign_name=SIGN_NAME,
    )

    await transport_for(OK_RESPONSE, seen=seen).send(ordered)

    assert '"TemplateParamSet": ["123456", "5"]' in seen[0].content.decode()


# --- 签名 ---------------------------------------------------------------------


async def test_the_authorization_header_has_the_tc3_shape(message: SmsMessage) -> None:
    """签名的形状错了只会拿到一句 AuthFailure，排查起来很贵，所以逐段钉住。"""
    seen: list[httpx.Request] = []

    await transport_for(OK_RESPONSE, seen=seen).send(message)

    auth = seen[0].headers["Authorization"]
    assert auth.startswith("TC3-HMAC-SHA256 Credential=ak/")
    assert "/sms/tc3_request," in auth
    assert "SignedHeaders=content-type;host;x-tc-action," in auth
    assert len(auth.split("Signature=")[1]) == 64


async def test_the_credential_date_follows_utc(message: SmsMessage) -> None:
    """按本地日期签名的话，UTC+8 每天有 8 小时会被判成过期签名。"""
    seen: list[httpx.Request] = []

    await transport_for(OK_RESPONSE, seen=seen).send(message)

    request = seen[0]
    expected = datetime.fromtimestamp(int(request.headers["X-TC-Timestamp"]), UTC)
    assert f"Credential=ak/{expected:%Y-%m-%d}/sms/tc3_request" in request.headers["Authorization"]


# --- 错误翻译 -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("AuthFailure.SignatureFailure", SmsConfigError),
        ("AuthFailure.SignatureExpire", SmsConfigError),
        ("FailedOperation.SignatureIncorrectOrUnapproved", SmsConfigError),
        ("FailedOperation.TemplateIncorrectOrUnapproved", SmsConfigError),
        ("FailedOperation.SmsSdkAppIdVerifyFail", SmsConfigError),
        ("InvalidParameterValue.IncorrectPhoneNumber", SmsMessageError),
        ("UnsupportedOperation.ContainDomesticAndInternationalPhoneNumber", SmsMessageError),
        ("LimitExceeded.PhoneNumberDailyLimit", SmsQuotaExceeded),
        ("LimitExceeded.PhoneNumberThirtySecondLimit", SmsDeliveryError),
        ("RequestLimitExceeded", SmsDeliveryError),
        ("InternalError", SmsDeliveryError),
    ],
)
async def test_the_outer_error_is_translated(
    message: SmsMessage, code: str, expected: type[Exception]
) -> None:
    with pytest.raises(expected):
        await transport_for(error_response(code)).send(message)


async def test_a_failed_send_status_is_translated_too(message: SmsMessage) -> None:
    """单号发送结果在 SendStatusSet 里，HTTP 和外层 Error 都看不出问题。"""
    with pytest.raises(SmsQuotaExceeded):
        await transport_for(status_response("LimitExceeded.PhoneNumberDailyLimit")).send(message)


async def test_an_unknown_code_falls_back_to_retryable(
    message: SmsMessage, caplog: pytest.LogCaptureFixture
) -> None:
    """认不出的码给"稍后再试"至少是可执行的建议，同时留一条日志好把表补全。"""
    with caplog.at_level("WARNING", logger="app.infra.sms.tencent"):  # noqa: SIM117
        with pytest.raises(SmsDeliveryError):
            await transport_for(error_response("SomeBrandNewError.Whatever")).send(message)

    assert "SomeBrandNewError.Whatever" in caplog.text


async def test_a_non_200_response_is_retryable(message: SmsMessage) -> None:
    """腾讯云的业务错误也是 200，非 200 说明是网关或限流层挡的。"""
    with pytest.raises(SmsDeliveryError):
        await transport_for(OK_RESPONSE, status_code=502).send(message)


async def test_an_unparsable_body_is_retryable(message: SmsMessage) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>网关错误页</html>")

    with pytest.raises(SmsDeliveryError):
        await _transport(handler).send(message)


async def test_a_network_failure_is_retryable(message: SmsMessage) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("连不上")

    with pytest.raises(SmsDeliveryError):
        await _transport(handler).send(message)


async def test_closing_releases_the_connection_pool(message: SmsMessage) -> None:
    """挂进 lifespan 的就是它，不关的话进程退出时 httpx 会抱怨连接未释放。"""
    transport = transport_for(OK_RESPONSE)

    await transport.aclose()

    assert transport._client.is_closed

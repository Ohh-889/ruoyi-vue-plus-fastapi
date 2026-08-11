"""一次发送的流程：启用开关、号码校验、通道选择、脱敏。"""

from __future__ import annotations

import logging

import pytest

from app.infra.sms import (
    DailyQuota,
    LogTransport,
    SmsConfig,
    SmsConfigError,
    SmsMessageError,
    SmsQuotaExceeded,
    SmsSender,
    mask_phone,
)
from tests.infra.redis.conftest import FakePrefixedRedis

from .conftest import PHONE, SIGN_NAME, TEMPLATE_ID, RecordingTransport


async def send(sender: SmsSender, *, to: str = PHONE) -> str:
    return await sender.send(to=to, template_id=TEMPLATE_ID, params={"code": "123456"})


async def test_the_message_carries_the_template_and_params(
    config: SmsConfig, transport: RecordingTransport
) -> None:
    await send(SmsSender(config, transport=transport))

    assert transport.last.template_id == TEMPLATE_ID
    assert transport.last.params == {"code": "123456"}


async def test_the_signature_comes_from_the_config(
    config: SmsConfig, transport: RecordingTransport
) -> None:
    """签名是账号级的，调用方每次都传的话，迟早有一处传的和报备的不一样。"""
    await send(SmsSender(config, transport=transport))

    assert transport.last.sign_name == SIGN_NAME


async def test_the_receipt_comes_back_to_the_caller(
    config: SmsConfig, transport: RecordingTransport
) -> None:
    """调用方要把它记进业务日志，用户报"没收到"时靠它去服务商那边对账。"""
    assert await send(SmsSender(config, transport=transport)) == "receipt-1"


async def test_sending_while_disabled_is_refused(transport: RecordingTransport) -> None:
    """关着时抛错而不是静默丢弃，免得上线后以为发出去了。"""
    sender = SmsSender(SmsConfig(enabled=False), transport=transport)

    with pytest.raises(SmsConfigError):
        await send(sender)

    assert transport.sent == []


@pytest.mark.parametrize("bad", ["1380013800", "138001380000", "1380013800a", "", "  "])
async def test_a_malformed_number_never_reaches_the_transport(
    config: SmsConfig, transport: RecordingTransport, bad: str
) -> None:
    """位数不对的号码发出去也是白花一条钱。"""
    with pytest.raises(SmsMessageError):
        await send(SmsSender(config, transport=transport), to=bad)

    assert transport.sent == []


async def test_the_number_is_trimmed_before_sending(
    config: SmsConfig, transport: RecordingTransport
) -> None:
    """从表单里复制粘贴常带一个尾空格。"""
    await send(SmsSender(config, transport=transport), to=f" {PHONE} ")

    assert transport.last.phone == PHONE


async def test_a_transport_failure_is_raised_as_is(config: SmsConfig) -> None:
    """认不出的异常原样上抛：一律包成"短信服务不可用"会让真正的 bug 藏进一个 503。"""
    transport = RecordingTransport(error=RuntimeError("服务商返回 500"))

    with pytest.raises(RuntimeError):
        await send(SmsSender(config, transport=transport))


async def test_the_number_is_masked_in_the_success_log(
    config: SmsConfig, transport: RecordingTransport, caplog: pytest.LogCaptureFixture
) -> None:
    """日志的可见范围远大于这次请求，完整号码不该躺在里面。"""
    with caplog.at_level(logging.INFO, logger="app.infra.sms.client"):
        await send(SmsSender(config, transport=transport))

    assert PHONE not in caplog.text
    assert mask_phone(PHONE) in caplog.text


async def test_the_params_stay_out_of_the_failure_log(
    config: SmsConfig, caplog: pytest.LogCaptureFixture
) -> None:
    """验证码就在 params 里，失败日志把它带出去等于白设计一个一次性码。

    码取一个不会出现在模板号里的值，否则断言会被模板号本身满足。
    """
    transport = RecordingTransport(error=RuntimeError("服务商超时"))
    sender = SmsSender(config, transport=transport)

    with caplog.at_level(logging.WARNING, logger="app.infra.sms.client"):  # noqa: SIM117
        with pytest.raises(RuntimeError):
            await sender.send(to=PHONE, template_id=TEMPLATE_ID, params={"code": "424242"})

    assert "424242" not in caplog.text


# --- 单号日限 -----------------------------------------------------------------


async def test_the_quota_is_taken_before_the_transport_is_reached(
    config: SmsConfig, transport: RecordingTransport, redis: FakePrefixedRedis
) -> None:
    """超限的那条一个字节都不该发出去，否则钱已经花了才拦。"""
    sender = SmsSender(config, transport=transport, quota=DailyQuota(1, client=redis))
    await send(sender)

    with pytest.raises(SmsQuotaExceeded):
        await send(sender)

    assert len(transport.sent) == 1


async def test_a_sender_without_a_quota_is_not_limited(
    config: SmsConfig, transport: RecordingTransport
) -> None:
    """SMS_DAILY_MAX_PER_PHONE=0 时不建计数器，也就不会每条短信都走一次 redis。"""
    sender = SmsSender(config, transport=transport)

    for _ in range(5):
        await send(sender)

    assert sender._quota is None


def test_the_quota_comes_from_the_config() -> None:
    """配了上限就得有人拦，装配漏了的话限量是静默失效的。"""
    assert SmsSender(SmsConfig(daily_max_per_phone=30))._quota is not None


async def test_the_masked_number_reaches_the_quota_failure_log(
    config: SmsConfig,
    transport: RecordingTransport,
    redis: FakePrefixedRedis,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """超限也是一次"没发出去"，运维要能在同一条日志上看到是哪个号。"""
    sender = SmsSender(config, transport=transport, quota=DailyQuota(0, client=redis))

    with caplog.at_level(logging.WARNING, logger="app.infra.sms.client"):  # noqa: SIM117
        with pytest.raises(SmsQuotaExceeded):
            await send(sender)

    assert mask_phone(PHONE) in caplog.text
    assert PHONE not in caplog.text


def test_masking_keeps_both_ends() -> None:
    assert mask_phone(PHONE) == "138****8000"


def test_masking_a_short_number_hides_everything() -> None:
    """短号盖不出中间四位，整串盖掉，别把它原样打出来。"""
    assert mask_phone("10086") == "*****"


# --- 通道选择 -----------------------------------------------------------------


def test_the_default_provider_is_the_log_transport() -> None:
    """没有服务商也要能把登录跑通，所以默认通道是它而不是"没有通道"。"""
    assert isinstance(SmsSender(SmsConfig())._transport, LogTransport)


def test_an_unknown_provider_fails_loudly() -> None:
    """悄悄回落到 log 等于生产以为在发短信，实际只在往日志里写验证码。

    凭据给全，否则会先被 SmsConfig 的必填校验拦下，测不到通道选择这一步。
    """
    config = SmsConfig(
        provider="aliyun",  # type: ignore[arg-type]
        access_key_id="ak",
        access_key_secret="sk",
        sign_name=SIGN_NAME,
    )

    with pytest.raises(SmsConfigError, match="不认识"):
        SmsSender(config)


async def test_the_log_transport_writes_the_code_where_a_developer_can_see_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """它就是拿来替代"手机收到短信"这一步的，看不到码就没用。"""
    sender = SmsSender(SmsConfig(sign_name=SIGN_NAME))

    with caplog.at_level(logging.WARNING, logger="app.infra.sms.client"):
        receipt = await send(sender)

    assert "123456" in caplog.text
    assert receipt
    # warning 级别是刻意的：这条通道跑在生产上就该在日志里刺眼
    assert caplog.records[-1].levelno == logging.WARNING

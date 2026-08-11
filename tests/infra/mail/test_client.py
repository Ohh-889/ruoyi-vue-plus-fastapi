import logging
from dataclasses import replace

import pytest
from aiosmtplib import (
    SMTPAuthenticationError,
    SMTPConnectError,
    SMTPRecipientsRefused,
    SMTPResponse,
    SMTPServerDisconnected,
)

from app.infra.mail import (
    Attachment,
    MailAccount,
    MailConfig,
    MailConfigError,
    MailDeliveryError,
    Mailer,
    MailMessageError,
)

from .conftest import HOST, RecordingTransport


def make_mailer(config: MailConfig, transport: RecordingTransport) -> Mailer:
    return Mailer(config, transport=transport)


async def send(mailer: Mailer, **overrides: object) -> str:
    kwargs: dict[str, object] = {
        "to": ["someone@example.com"],
        "subject": "验证码",
        "text": "您的验证码是 123456。",
    }
    kwargs.update(overrides)
    return await mailer.send(**kwargs)  # type: ignore[arg-type]


async def test_send_returns_the_message_id(
    config: MailConfig, transport: RecordingTransport
) -> None:
    """调用方拿它去关联业务日志、服务商投递记录和退信报文。"""
    message_id = await send(make_mailer(config, transport))

    assert message_id == transport.last_message["Message-ID"]


async def test_send_uses_the_injected_config(
    config: MailConfig, transport: RecordingTransport
) -> None:
    await send(make_mailer(config, transport))

    assert transport.last_message["From"] == "客服 <no-reply@example.com>"
    assert transport.last_sender.user == "ops@example.com"


async def test_per_send_account_does_not_leak_into_the_next_send(
    config: MailConfig, transport: RecordingTransport
) -> None:
    """按次账号是值对象，不去改共享配置，所以并发和连发都不会串。"""
    mailer = make_mailer(config, transport)

    await send(mailer, account=MailAccount(user="sales@example.com", password="other"))
    await send(mailer)

    assert transport.sent[0][1].user == "sales@example.com"
    assert transport.sent[1][1].user == "ops@example.com"


async def test_disabled_mailer_refuses_to_send(transport: RecordingTransport) -> None:
    """关掉时要抛错而不是静默丢弃，否则上线后以为发出去了。"""
    mailer = make_mailer(MailConfig(enabled=False), transport)

    with pytest.raises(MailConfigError, match="未启用"):
        await send(mailer)

    assert transport.sent == []


async def test_html_body_reaches_the_transport(
    config: MailConfig, transport: RecordingTransport
) -> None:
    await send(make_mailer(config, transport), html="<p>您的验证码是 123456。</p>")

    types = [part.get_content_type() for part in transport.last_message.walk()]
    assert "text/html" in types


async def test_attachments_reach_the_transport(
    config: MailConfig, transport: RecordingTransport
) -> None:
    await send(
        make_mailer(config, transport),
        attachments=[Attachment("报表.xlsx", b"bytes")],
    )

    assert [p.get_filename() for p in transport.last_message.iter_attachments()] == ["报表.xlsx"]


async def test_attachments_over_the_limit_never_reach_the_transport(
    config: MailConfig, transport: RecordingTransport
) -> None:
    """超了当场拒：等服务商退信要先把整封信传上去，那时候带宽和等待都已经花掉了。"""
    mailer = make_mailer(replace(config, attachment_max_bytes=1024 * 1024), transport)

    with pytest.raises(MailMessageError, match="超过上限"):
        await send(mailer, attachments=[Attachment("大.bin", b"x" * (1024 * 1024 + 1))])

    assert transport.sent == []


async def test_the_limit_counts_every_attachment_together(
    config: MailConfig, transport: RecordingTransport
) -> None:
    """按总大小算：一封信拆成两个刚好合规的附件，服务商那边照样是一封超大的信。"""
    mailer = make_mailer(replace(config, attachment_max_bytes=1024 * 1024), transport)
    half = Attachment("半.bin", b"x" * (600 * 1024))

    with pytest.raises(MailMessageError, match="超过上限"):
        await send(mailer, attachments=[half, half])

    assert transport.sent == []


async def test_attachments_within_the_limit_still_go_out(
    config: MailConfig, transport: RecordingTransport
) -> None:
    mailer = make_mailer(replace(config, attachment_max_bytes=1024 * 1024), transport)

    await send(mailer, attachments=[Attachment("小.bin", b"x" * 1024)])

    assert len(transport.sent) == 1


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (SMTPConnectError("connection refused"), MailDeliveryError),
        (SMTPServerDisconnected("gone"), MailDeliveryError),
        (SMTPAuthenticationError(535, "bad credentials"), MailConfigError),
        (SMTPRecipientsRefused([SMTPResponse(550, "no such user")]), MailMessageError),
        (ValueError("start_tls and use_tls are not compatible"), MailConfigError),
    ],
)
async def test_smtp_errors_are_classified_by_whether_retrying_helps(
    config: MailConfig, error: Exception, expected: type[Exception]
) -> None:
    mailer = make_mailer(config, RecordingTransport(error=error))

    with pytest.raises(expected):
        await send(mailer)


async def test_unrecognised_errors_are_not_swallowed(config: MailConfig) -> None:
    """包成 MailDeliveryError 会让调用方以为重试有用，也把真正的 bug 藏进一个 503。"""
    mailer = make_mailer(config, RecordingTransport(error=RuntimeError("boom")))

    with pytest.raises(RuntimeError, match="boom"):
        await send(mailer)


async def test_success_is_logged_with_the_message_id(
    config: MailConfig, transport: RecordingTransport, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.infra.mail.client"):
        message_id = await send(make_mailer(config, transport))

    assert message_id in caplog.text
    assert HOST in caplog.text


async def test_failure_is_logged_before_raising(
    config: MailConfig, caplog: pytest.LogCaptureFixture
) -> None:
    """用户报"没收到"时，得能分清是没发、发失败了、还是对方拦了。"""
    mailer = make_mailer(config, RecordingTransport(error=SMTPConnectError("refused")))

    with caplog.at_level(logging.WARNING, logger="app.infra.mail.client"):
        with pytest.raises(MailDeliveryError):
            await send(mailer)

    assert "邮件发送失败" in caplog.text
    assert "refused" in caplog.text


async def test_logs_do_not_contain_recipient_addresses(
    config: MailConfig, transport: RecordingTransport, caplog: pytest.LogCaptureFixture
) -> None:
    """日志的可见范围比一次请求大得多，凭 message_id 就够定位。"""
    with caplog.at_level(logging.INFO, logger="app.infra.mail.client"):
        await send(make_mailer(config, transport), to=["private@example.com"])

    assert "private@example.com" not in caplog.text

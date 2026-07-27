from email.utils import parsedate_to_datetime

import pytest

from app.infra.mail import Attachment, MailMessageError
from app.infra.mail.message import build_message

SENDER = "客服 <no-reply@example.com>"


def build(**overrides: object):
    kwargs: dict[str, object] = {
        "sender": SENDER,
        "to": ["someone@example.com"],
        "subject": "验证码",
        "text": "您的验证码是 123456。",
    }
    kwargs.update(overrides)
    return build_message(**kwargs)  # type: ignore[arg-type]


def test_message_carries_a_date_header() -> None:
    """RFC 5322 里 Date 是必填头，标准库和 aiosmtplib 都不会替你补。"""
    message = build()

    assert parsedate_to_datetime(message["Date"]) is not None


def test_message_id_uses_the_sender_domain() -> None:
    """make_msgid 默认取本机 hostname，容器里那串随机 ID 和发件域对不上会被扣分。"""
    message = build()

    assert message["Message-ID"].endswith("@example.com>")


def test_each_message_gets_its_own_id() -> None:
    assert build()["Message-ID"] != build()["Message-ID"]


def test_plain_text_only_message_stays_single_part() -> None:
    message = build()

    assert message.get_content_type() == "text/plain"


def test_html_message_keeps_a_plain_text_alternative() -> None:
    """只有 text/html 的信在纯文本客户端里是空白，反垃圾评分也会扣。"""
    message = build(html="<p>您的验证码是 123456。</p>")

    types = [part.get_content_type() for part in message.walk()]
    assert "multipart/alternative" in types
    assert "text/plain" in types
    assert "text/html" in types


def test_attachment_nests_the_alternative_inside_a_mixed_part() -> None:
    message = build(
        html="<p>详见附件</p>",
        attachments=[Attachment("报表.xlsx", b"bytes", "application/octet-stream")],
    )

    assert message.get_content_type() == "multipart/mixed"
    types = [part.get_content_type() for part in message.walk()]
    assert "multipart/alternative" in types
    assert "application/octet-stream" in types


def test_attachment_filename_survives_non_ascii() -> None:
    message = build(attachments=[Attachment("报表.xlsx", b"bytes")])

    filenames = [part.get_filename() for part in message.iter_attachments()]
    assert filenames == ["报表.xlsx"]


@pytest.mark.parametrize("content_type", ["", "octet-stream", "/", "application/"])
def test_unusable_content_type_falls_back_to_a_binary_stream(content_type: str) -> None:
    """前端上传带上来的 Content-Type 什么都可能是。"""
    message = build(attachments=[Attachment("f.bin", b"bytes", content_type)])

    parts = list(message.iter_attachments())
    assert parts[0].get_content_type() == "application/octet-stream"


def test_newline_in_subject_becomes_a_message_error() -> None:
    """头注入被标准库堵死了，但它抛的 ValueError 不接住会变成一个 500。"""
    with pytest.raises(MailMessageError, match="邮件内容不合法"):
        build(subject="验证码\r\nBcc: attacker@example.com")


def test_empty_recipient_list_is_rejected() -> None:
    with pytest.raises(MailMessageError, match="收件人不能为空"):
        build(to=[])


@pytest.mark.parametrize("sender", ["", "not-an-address", "no-reply@", "@example.com"])
def test_malformed_sender_is_rejected(sender: str) -> None:
    with pytest.raises(MailMessageError, match="发件人地址不合法"):
        build(sender=sender)


def test_cc_goes_into_its_own_header() -> None:
    message = build(cc=["boss@example.com", "audit@example.com"])

    assert message["Cc"] == "boss@example.com, audit@example.com"

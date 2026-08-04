"""验证码邮件的两份正文。"""

from __future__ import annotations

from datetime import timedelta

from app.modules.emailcode import mail

TTL = timedelta(minutes=5)


def test_the_html_body_carries_the_code_and_its_lifetime() -> None:
    body = mail.render_html("123456", TTL)

    assert "123456" in body
    assert "5 分钟内有效" in body


def test_the_text_body_carries_the_code_and_its_lifetime() -> None:
    body = mail.render_text("123456", TTL)

    assert "123456" in body
    assert "5 分钟内有效" in body


def test_a_sub_minute_lifetime_is_still_reported_as_one_minute() -> None:
    """说成"0 分钟内有效"等于告诉用户手里这个码是废的。"""
    body = mail.render_html("123456", timedelta(seconds=30))

    assert "1 分钟内有效" in body

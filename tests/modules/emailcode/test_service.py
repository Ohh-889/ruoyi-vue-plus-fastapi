"""发码和验码的用例测试。"""

from __future__ import annotations

import pytest
from aiosmtplib import SMTPConnectError

from app.infra.mail import MailDeliveryError
from app.modules.emailcode.constants import CODE_LENGTH, COOLDOWN_NAMESPACE
from app.modules.emailcode.exceptions import (
    EmailCodeExpired,
    EmailCodeMismatch,
    EmailCodeTooFrequent,
)
from app.modules.emailcode.service import EmailCodeService
from tests.infra.mail.conftest import RecordingTransport
from tests.infra.redis.conftest import FakePrefixedRedis

from .conftest import EMAIL, RESEND_INTERVAL, code_in


async def test_sending_mails_a_code_to_the_address(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    await service.send(EMAIL)

    assert len(transport.sent) == 1
    assert transport.last_message["To"] == EMAIL


async def test_the_mailed_code_is_all_digits_and_fixed_length(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    """纯数字是为了手机上好输，定长是为了输入框能限位。"""
    await service.send(EMAIL)

    code = code_in(transport)

    assert len(code) == CODE_LENGTH
    assert code.isdigit()


async def test_the_mail_carries_a_text_body_beside_the_html_one(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    """只有 HTML 的信在纯文本客户端里是一片空白，反垃圾评分也会扣。"""
    await service.send(EMAIL)

    message = transport.last_message
    html = message.get_body(preferencelist=("html",))

    assert message.get_body(preferencelist=("plain",)) is not None
    assert html is not None
    assert code_in(transport) in str(html.get_content())


async def test_the_mailed_code_is_what_verify_accepts(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    await service.send(EMAIL)

    await service.verify(EMAIL, code_in(transport))


async def test_two_sends_produce_different_codes(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    """码可预测的话，冷却和有效期都没有意义。"""
    await service.send(EMAIL)
    first = code_in(transport)

    await service.send("other@example.com")
    second = code_in(transport)

    # 两个随机码撞上的概率是 1/10^6，撞了当作失败：真出问题时它会稳定地撞
    assert first != second


async def test_a_wrong_code_is_refused(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    await service.send(EMAIL)

    with pytest.raises(EmailCodeMismatch):
        await service.verify(EMAIL, "000000")


async def test_a_code_only_works_once(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    """验过就作废。留着的话，泄漏出去的那个码在有效期内可以一直用。"""
    await service.send(EMAIL)
    code = code_in(transport)
    await service.verify(EMAIL, code)

    with pytest.raises(EmailCodeExpired):
        await service.verify(EMAIL, code)


async def test_a_wrong_answer_leaves_the_code_usable(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    """答错不作废：手滑输错一个数字不该让用户重新收一封信，还得等满冷却才发得出去。

    挡暴力猜码的是登录侧的 LoginLockout，不是这里。
    """
    await service.send(EMAIL)
    code = code_in(transport)

    with pytest.raises(EmailCodeMismatch):
        await service.verify(EMAIL, "000000")

    await service.verify(EMAIL, code)


async def test_a_wrong_answer_does_not_cost_a_new_mail(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    """输错之后不必重发，所以发信条数不该跟着涨。"""
    await service.send(EMAIL)

    with pytest.raises(EmailCodeMismatch):
        await service.verify(EMAIL, "000000")

    assert len(transport.sent) == 1


async def test_verifying_without_ever_sending_is_refused(service: EmailCodeService) -> None:
    with pytest.raises(EmailCodeExpired):
        await service.verify(EMAIL, "123456")


async def test_surrounding_spaces_are_tolerated(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    """从邮件里复制粘贴常带一个尾空格。"""
    await service.send(EMAIL)

    await service.verify(EMAIL, f" {code_in(transport)} ")


# --- 重发冷却 -----------------------------------------------------------------


async def test_a_second_send_within_the_cooldown_is_refused(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    await service.send(EMAIL)

    with pytest.raises(EmailCodeTooFrequent):
        await service.send(EMAIL)

    assert len(transport.sent) == 1


async def test_the_refusal_says_how_long_to_wait(service: EmailCodeService) -> None:
    await service.send(EMAIL)

    with pytest.raises(EmailCodeTooFrequent) as caught:
        await service.send(EMAIL)

    assert caught.value.retry_after_seconds == int(RESEND_INTERVAL.total_seconds())


async def test_the_refusal_counts_down_instead_of_repeating_the_interval(
    service: EmailCodeService, redis: FakePrefixedRedis
) -> None:
    """回归：报的是这次还要等多久，不是一个周期有多长。前端拿它做倒计时按钮。"""
    await service.send(EMAIL)
    await redis.expire(f"{COOLDOWN_NAMESPACE}:{EMAIL}", 10)

    with pytest.raises(EmailCodeTooFrequent) as caught:
        await service.send(EMAIL)

    assert caught.value.retry_after_seconds == 10


async def test_the_cooldown_is_per_address(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    await service.send(EMAIL)

    await service.send("other@example.com")

    assert len(transport.sent) == 2


async def test_a_refused_resend_leaves_the_first_code_alone(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    """被冷却挡下的那次不该把已经发出去的码覆盖掉，用户手里那封信还得能用。"""
    await service.send(EMAIL)
    code = code_in(transport)

    with pytest.raises(EmailCodeTooFrequent):
        await service.send(EMAIL)

    await service.verify(EMAIL, code)


async def test_a_failed_delivery_keeps_the_cooldown(
    service: EmailCodeService, transport: RecordingTransport
) -> None:
    """发不出去也不放开冷却：回滚的话，一个投递必然失败的地址就成了不限速的重试入口。"""
    transport.error = SMTPConnectError("connection refused")

    with pytest.raises(MailDeliveryError):
        await service.send(EMAIL)

    transport.error = None
    with pytest.raises(EmailCodeTooFrequent):
        await service.send(EMAIL)

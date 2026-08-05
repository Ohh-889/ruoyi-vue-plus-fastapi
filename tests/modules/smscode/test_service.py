"""发码和验码的用例测试。"""

from __future__ import annotations

import pytest

from app.modules.smscode.constants import CODE_LENGTH, COOLDOWN_NAMESPACE
from app.modules.smscode.exceptions import SmsCodeExpired, SmsCodeMismatch, SmsCodeTooFrequent
from app.modules.smscode.service import SmsCodeService
from tests.infra.redis.conftest import FakePrefixedRedis
from tests.infra.sms.conftest import RecordingTransport

from .conftest import OTHER_PHONE, PHONE, RESEND_INTERVAL, TEMPLATE_ID, code_in


async def test_sending_texts_a_code_to_the_number(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    await service.send(PHONE)

    assert len(transport.sent) == 1
    assert transport.last.phone == PHONE


async def test_the_configured_template_is_used(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """模板号配错的话短信发不出去，而服务商的报错要到线上才看得见。"""
    await service.send(PHONE)

    assert transport.last.template_id == TEMPLATE_ID


async def test_the_texted_code_is_all_digits_and_fixed_length(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """纯数字定长，短信要手输，输入框才好限位。"""
    await service.send(PHONE)

    code = code_in(transport)

    assert len(code) == CODE_LENGTH
    assert code.isdigit()


async def test_the_texted_code_is_what_verify_accepts(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    await service.send(PHONE)

    await service.verify(PHONE, code_in(transport))


async def test_two_sends_produce_different_codes(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """码可预测的话，冷却和有效期都没有意义。"""
    await service.send(PHONE)
    first = code_in(transport)

    await service.send(OTHER_PHONE)
    second = code_in(transport)

    # 两个随机码撞上的概率是 1/10^6，撞了当作失败：真出问题时它会稳定地撞
    assert first != second


async def test_a_wrong_code_is_refused(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    await service.send(PHONE)

    with pytest.raises(SmsCodeMismatch):
        await service.verify(PHONE, "000000")


async def test_a_code_only_works_once(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """验过就作废。留着的话，泄漏出去的那个码在有效期内可以一直用。"""
    await service.send(PHONE)
    code = code_in(transport)
    await service.verify(PHONE, code)

    with pytest.raises(SmsCodeExpired):
        await service.verify(PHONE, code)


async def test_a_wrong_answer_leaves_the_code_usable(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """答错不作废：手滑输错一个数字不该让用户重新发一条短信，还得等满冷却才发得出去。

    挡暴力猜码的是登录侧的 LoginLockout，不是这里。
    """
    await service.send(PHONE)
    code = code_in(transport)

    with pytest.raises(SmsCodeMismatch):
        await service.verify(PHONE, "000000")

    await service.verify(PHONE, code)


async def test_a_wrong_answer_does_not_cost_a_new_message(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """输错之后不必重发，所以短信条数不该跟着涨——这条盯的是那笔钱。"""
    await service.send(PHONE)

    with pytest.raises(SmsCodeMismatch):
        await service.verify(PHONE, "000000")

    assert len(transport.sent) == 1


async def test_verifying_without_ever_sending_is_refused(service: SmsCodeService) -> None:
    with pytest.raises(SmsCodeExpired):
        await service.verify(PHONE, "123456")


async def test_surrounding_spaces_are_tolerated(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """从短信里复制粘贴常带一个尾空格。"""
    await service.send(PHONE)

    await service.verify(PHONE, f" {code_in(transport)} ")


# --- 重发冷却 -----------------------------------------------------------------


async def test_a_second_send_within_the_cooldown_is_refused(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """短信按条计费，这是发码接口目前唯一的防滥用手段。"""
    await service.send(PHONE)

    with pytest.raises(SmsCodeTooFrequent):
        await service.send(PHONE)

    assert len(transport.sent) == 1


async def test_the_refusal_says_how_long_to_wait(service: SmsCodeService) -> None:
    await service.send(PHONE)

    with pytest.raises(SmsCodeTooFrequent) as caught:
        await service.send(PHONE)

    assert caught.value.retry_after_seconds == int(RESEND_INTERVAL.total_seconds())


async def test_the_refusal_counts_down_instead_of_repeating_the_interval(
    service: SmsCodeService, redis: FakePrefixedRedis
) -> None:
    """回归：报的是这次还要等多久，不是一个周期有多长。前端拿它做倒计时按钮。"""
    await service.send(PHONE)
    await redis.expire(f"{COOLDOWN_NAMESPACE}:{PHONE}", 10)

    with pytest.raises(SmsCodeTooFrequent) as caught:
        await service.send(PHONE)

    assert caught.value.retry_after_seconds == 10


async def test_the_cooldown_is_per_number(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    await service.send(PHONE)

    await service.send(OTHER_PHONE)

    assert len(transport.sent) == 2


async def test_a_refused_resend_leaves_the_first_code_alone(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """被冷却挡下的那次不该把已经发出去的码覆盖掉，用户手机里那条还得能用。"""
    await service.send(PHONE)
    code = code_in(transport)

    with pytest.raises(SmsCodeTooFrequent):
        await service.send(PHONE)

    await service.verify(PHONE, code)


async def test_a_failed_delivery_keeps_the_cooldown(
    service: SmsCodeService, transport: RecordingTransport
) -> None:
    """发不出去也不放开冷却：回滚的话，一个发送必然失败的号码就成了不限速的重试入口。"""
    transport.error = RuntimeError("服务商超时")

    with pytest.raises(RuntimeError):
        await service.send(PHONE)

    transport.error = None
    with pytest.raises(SmsCodeTooFrequent):
        await service.send(PHONE)

"""算术验证码测试：验算出来的答案能不能填得进输入框。"""

from __future__ import annotations

import pytest

from app.modules.captcha.generators import MathCaptchaGenerator


async def test_a_math_captcha_answers_with_an_integer() -> None:
    generator = MathCaptchaGenerator(number_length=2)

    for _ in range(50):
        captcha = await generator.create()

        assert captcha.code.isdigit()


async def test_a_math_captcha_never_answers_with_a_negative_number() -> None:
    # 减法会先把大数换到前面。多跑几次，防偶发
    generator = MathCaptchaGenerator(number_length=2)

    for _ in range(100):
        captcha = await generator.create()

        assert not captcha.code.startswith("-")


def test_a_nonsensical_operand_size_fails_loudly() -> None:
    # 位数 0 时两个操作数只能是 0，题面和答案都固定，等于没有验证码。要在装配期就炸
    with pytest.raises(ValueError):
        MathCaptchaGenerator(number_length=0)

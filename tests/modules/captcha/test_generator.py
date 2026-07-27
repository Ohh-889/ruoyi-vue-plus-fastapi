"""生成器测试：只验"出的题合不合规矩"，不去断言图长什么样（那得靠人眼）。"""

from __future__ import annotations

import base64

import pytest

from app.modules.captcha.generator import CharCaptchaGenerator, MathCaptchaGenerator

#: PNG 的魔数，用来确认返回的确实是一张能解出来的图，而不是随便一串 base64
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


async def test_a_char_captcha_has_the_configured_length() -> None:
    captcha = await CharCaptchaGenerator(length=6).create()

    assert len(captcha.code) == 6


async def test_char_captchas_avoid_look_alike_characters() -> None:
    generator = CharCaptchaGenerator(length=8)

    for _ in range(50):
        captcha = await generator.create()

        assert not set(captcha.code) & set("01O2ILZ")


async def test_the_image_is_a_real_png() -> None:
    captcha = await CharCaptchaGenerator().create()

    assert base64.b64decode(captcha.image_base64).startswith(_PNG_MAGIC)


async def test_the_image_carries_no_data_url_prefix() -> None:
    # 前缀由前端拼，混进来会让 <img src> 变成 data:image/png;base64,data:image/...
    captcha = await CharCaptchaGenerator().create()

    assert not captcha.image_base64.startswith("data:")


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


@pytest.mark.parametrize(
    ("generator_type", "kwargs"),
    [(CharCaptchaGenerator, {"length": 0}), (MathCaptchaGenerator, {"number_length": 0})],
)
def test_a_nonsensical_size_fails_loudly(generator_type: type, kwargs: dict[str, int]) -> None:
    # 长度 0 会生成空答案，那时任何输入都算对——必须在装配期就炸，而不是上线后静默放行
    with pytest.raises(ValueError):
        generator_type(**kwargs)

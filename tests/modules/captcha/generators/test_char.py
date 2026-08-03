"""字符验证码测试：只验"出的题合不合规矩"，不去断言图长什么样（那得靠人眼）。

画图那部分由 base.py 的 ImageGenerator 提供，两种验证码共用，在这里一起测了。
"""

from __future__ import annotations

import base64

import pytest

from app.modules.captcha.generators import CharCaptchaGenerator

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


def test_a_nonsensical_length_fails_loudly() -> None:
    # 长度 0 会生成空答案，那时任何输入都算对。要在装配期就炸，不能上线后静默放行
    with pytest.raises(ValueError):
        CharCaptchaGenerator(length=0)

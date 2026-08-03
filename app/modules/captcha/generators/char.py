"""字符验证码：图上画什么，答案就是什么。"""

from __future__ import annotations

import secrets

from app.modules.captcha.constants import ALPHABET
from app.modules.captcha.generators.base import GeneratedCaptcha, ImageGenerator


class CharCaptchaGenerator(ImageGenerator):
    def __init__(self, length: int = 4) -> None:
        super().__init__()
        if length < 1:
            # 长度 0 会生成空答案，那时任何输入都算对。
            raise ValueError("验证码位数至少是 1")
        self._length = length

    async def create(self) -> GeneratedCaptcha:
        # secrets 而不是 random：后者是梅森旋转，看到足够多输出就能推出后续序列。
        code = "".join(secrets.choice(ALPHABET) for _ in range(self._length))
        return GeneratedCaptcha(code=code, image_base64=await self._render(code))

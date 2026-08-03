"""算术验证码：图上是算式，答案是算出来的结果。"""

from __future__ import annotations

import operator
import secrets
from collections.abc import Callable

from app.modules.captcha.generators.base import GeneratedCaptcha, ImageGenerator

# 不含除法：除不尽时答案是小数，用户不知道该填几位。
_MATH_OPS: dict[str, Callable[[int, int], int]] = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
}


class MathCaptchaGenerator(ImageGenerator):
    def __init__(self, number_length: int = 1) -> None:
        super().__init__()
        if number_length < 1:
            raise ValueError("操作数位数至少是 1")
        # 操作数范围 [0, 10^n)：n=1 个位数，n=2 两位数。
        self._limit = 10**number_length

    async def create(self) -> GeneratedCaptcha:
        left, right = secrets.randbelow(self._limit), secrets.randbelow(self._limit)
        symbol = secrets.choice(list(_MATH_OPS))
        if symbol == "-" and left < right:
            # 保证结果非负，省得用户纠结要不要填负号。
            left, right = right, left
        answer = str(_MATH_OPS[symbol](left, right))

        question = f"{left}{symbol}{right}=?"
        return GeneratedCaptcha(code=answer, image_base64=await self._render(question))

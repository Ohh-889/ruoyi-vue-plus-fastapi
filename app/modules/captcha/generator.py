"""生成验证码文本并画成图。

渲染放线程池：一张 160x60 约 1ms，纯 CPU，在事件循环里会挡住所有并发请求。

每个实例自己建一个 ImageCaptcha。它缓存的 PIL 字体对象多线程共用不安全，
而新建一个只贵约 0.15ms，所以按请求各建各的（见 dependencies.py）。
"""

from __future__ import annotations

import base64
import operator
import secrets
from collections.abc import Callable
from dataclasses import dataclass

import anyio.to_thread
from captcha.image import ImageCaptcha

from app.modules.captcha.constants import ALPHABET, IMAGE_HEIGHT, IMAGE_WIDTH

# 不含除法：除不尽时答案是小数，用户不知道该填几位。
_MATH_OPS: dict[str, Callable[[int, int], int]] = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
}


@dataclass(frozen=True, slots=True)
class GeneratedCaptcha:
    """图和答案。算术验证码里两者不同：图上是 3+5=?，答案是 8。"""

    code: str
    # PNG 的 base64，不带 data:image/png;base64, 前缀。
    image_base64: str


class CaptchaGenerator:
    """出题者的基类，给 service 标类型、给测试替身继承。

    create 是 async 的，实现方需要余地把画图挪出事件循环。
    """

    async def create(self) -> GeneratedCaptcha:
        raise NotImplementedError


class _ImageGenerator(CaptchaGenerator):
    """把一串文本画成 PNG 的 base64。两个生成器共用。"""

    def __init__(self) -> None:
        self._image = ImageCaptcha(width=IMAGE_WIDTH, height=IMAGE_HEIGHT)

    async def _render(self, text: str) -> str:
        return await anyio.to_thread.run_sync(self._render_blocking, text)

    def _render_blocking(self, text: str) -> str:
        buffer = self._image.generate(text)
        return base64.b64encode(buffer.getvalue()).decode()


class CharCaptchaGenerator(_ImageGenerator):
    """字符验证码：图上画什么，答案就是什么。"""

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


class MathCaptchaGenerator(_ImageGenerator):
    """算术验证码：图上是算式，答案是算出来的结果。"""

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

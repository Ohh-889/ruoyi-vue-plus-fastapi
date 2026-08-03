"""所有验证码共同的形状，以及两种验证码共用的画图。

渲染放线程池：一张 160x60 约 1ms，纯 CPU，在事件循环里会挡住所有并发请求。

每个实例自己建一个 ImageCaptcha。它缓存的 PIL 字体对象多线程共用不安全，
而新建一个只贵约 0.15ms，所以按请求各建各的（见 api/deps.py）。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

import anyio.to_thread
from captcha.image import ImageCaptcha

from app.modules.captcha.constants import IMAGE_HEIGHT, IMAGE_WIDTH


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


class ImageGenerator(CaptchaGenerator):
    """把一串文本画成 PNG 的 base64。同目录下两种验证码共用，不出这个包。"""

    def __init__(self) -> None:
        self._image = ImageCaptcha(width=IMAGE_WIDTH, height=IMAGE_HEIGHT)

    async def _render(self, text: str) -> str:
        return await anyio.to_thread.run_sync(self._render_blocking, text)

    def _render_blocking(self, text: str) -> str:
        buffer = self._image.generate(text)
        return base64.b64encode(buffer.getvalue()).decode()

"""出题：生成验证码文本，并把它画成图。

对标 RuoYi 的 `RandomGenerator` / `MathGenerator` + hutool 的 `WaveAndCircleCaptcha`。
扭曲、干扰弧线、噪点由 `captcha` 库内部自带，不用像 hutool 那样一件件 setFont、拼滤镜。

**为什么画图要 `to_thread`**：一张 160x60 的图实测约 1ms（冷启动含字体加载约 13ms）。
1ms 听起来不多，但它是**纯 CPU**、在事件循环里就是硬卡住 1ms，并发 100 时后面的请求
（包括别的接口）全部排队。挪进线程池的代价只有一次线程切换。

**为什么每个实例自己持有一个 `ImageCaptcha`**：库里的 `truefonts` 是缓存在实例上的 PIL
字体对象，PIL 的字体渲染在多线程下共用同一个对象并不安全。而实测新建实例（含字体加载）
只比复用贵约 0.15ms，所以按请求各用各的，把这个问题从根上去掉——`dependencies.py` 每个
请求构造一个生成器。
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

#: 算术验证码支持的运算，对标 hutool MathGenerator。**不含除法**：除不尽的时候答案是小数，
#: 用户不知道该填几位。
_MATH_OPS: dict[str, Callable[[int, int], int]] = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
}


@dataclass(frozen=True, slots=True)
class GeneratedCaptcha:
    """出好的一道题：给人看的图 + 只有服务端知道的答案。

    对算术验证码来说两者不是一回事：图上是 `3+5=?`，答案是 `8`。
    """

    #: 正确答案。**不会进响应**——`schemas.CaptchaResponse` 里根本没有放它的字段。
    code: str
    #: PNG 图片的 base64，**不带** `data:image/png;base64,` 前缀（前缀由前端拼）。
    image_base64: str


class CaptchaGenerator:
    """出题者。字符验证码和算术验证码是它的两个实现。

    **这不是 DDD 里那种"端口"**（普通档不建端口，CLAUDE.md 2.3），只是一个让 `service.py`
    有类型可标、让测试替身有东西可继承的基类，和它的实现待在同一个文件里。

    `create` 声明成 async 是刻意的：画图是 CPU 活，实现方需要有余地把它挪出事件循环。
    """

    async def create(self) -> GeneratedCaptcha:
        raise NotImplementedError


class _ImageGenerator(CaptchaGenerator):
    """两个生成器共用的绘图部分：把一串文本画成 PNG 的 base64。

    子类各自决定"图上画什么、答案是什么"，画的动作是同一件事。
    """

    def __init__(self) -> None:
        self._image = ImageCaptcha(width=IMAGE_WIDTH, height=IMAGE_HEIGHT)

    async def _render(self, text: str) -> str:
        return await anyio.to_thread.run_sync(self._render_blocking, text)

    def _render_blocking(self, text: str) -> str:
        buffer = self._image.generate(text)
        # 不带 data:image/png;base64, 前缀：前端 <img src> 自己拼。多传这 22 个字节对
        # 每天几十万次的接口没必要，而且省得前后端为"到底谁拼"来回改。
        return base64.b64encode(buffer.getvalue()).decode()


class CharCaptchaGenerator(_ImageGenerator):
    """字符验证码：图上画什么，答案就是什么。对标 RuoYi 的 RandomGenerator。"""

    def __init__(self, length: int = 4) -> None:
        super().__init__()
        if length < 1:
            # 长度 0 会生成空答案，那时任何输入都算对。必须在装配期就炸，不能静默放行
            raise ValueError("验证码位数至少是 1")
        self._length = length

    async def create(self) -> GeneratedCaptcha:
        # 用 secrets 而不是 random：random 是梅森旋转，观察到足够多的输出就能推出后续序列。
        # 验证码是安全场景，必须用密码学安全的随机源。
        code = "".join(secrets.choice(ALPHABET) for _ in range(self._length))
        return GeneratedCaptcha(code=code, image_base64=await self._render(code))


class MathCaptchaGenerator(_ImageGenerator):
    """算术验证码：图上是算式，答案是算出来的结果。对标 RuoYi 的 MathGenerator + SpEL。

    RuoYi 那边要把 `3+5=` 交给 SpEL 表达式引擎求值；这里直接用 Python 算，不需要引入
    "把字符串当代码跑"的东西——那类引擎一旦被塞进用户可控的字符串就是远程执行漏洞。
    """

    def __init__(self, number_length: int = 1) -> None:
        super().__init__()
        if number_length < 1:
            raise ValueError("操作数位数至少是 1")
        # 操作数范围 [0, 10^n)：n=1 → 个位数，n=2 → 两位数。对标 hutool 的 getLimit()。
        self._limit = 10**number_length

    async def create(self) -> GeneratedCaptcha:
        left, right = secrets.randbelow(self._limit), secrets.randbelow(self._limit)
        symbol = secrets.choice(list(_MATH_OPS))
        if symbol == "-" and left < right:
            # 保证结果非负：让用户填负号既不友好，也和"答案不能为空"之外的输入校验纠缠。
            left, right = right, left
        answer = str(_MATH_OPS[symbol](left, right))

        # 图上画题目，答案单独返回去存——这是算术验证码和字符验证码唯一的区别。
        question = f"{left}{symbol}{right}=?"
        return GeneratedCaptcha(code=answer, image_base64=await self._render(question))

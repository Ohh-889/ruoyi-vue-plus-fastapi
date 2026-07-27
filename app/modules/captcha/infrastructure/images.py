"""`CaptchaFactory` 的两个实现：字符验证码、算术验证码。

对标 RuoYi 的 `RandomGenerator` / `MathGenerator` + hutool 的 `WaveAndCircleCaptcha`。
扭曲、干扰弧线、噪点由 `captcha` 库内部自带，不用像 hutool 那样一件件 setFont、拼滤镜。

**为什么在 infrastructure 而不是 domain**：这里 import 第三方绘图库，领域层不许碰
（CLAUDE.md 第 7 条）。领域层只认 `domain/ports.py` 里那个 `CaptchaFactory`。

**为什么画图要 `to_thread`**：一张 160x60 的图实测约 1ms（冷启动含字体加载约 13ms）。
1ms 听起来不多，但它是**纯 CPU**、在事件循环里就是硬卡住 1ms，并发 100 时后面的请求
（包括别的接口）全部排队。挪进线程池的代价只有一次线程切换。

**为什么每个实例自己持有一个 `ImageCaptcha`**：库里的 `truefonts` 是缓存在实例上的 PIL
字体对象，PIL 的字体渲染在多线程下共用同一个对象并不安全。而实测新建实例（含字体加载）
只比复用贵约 0.15ms，所以按请求各用各的，把这个问题从根上去掉——`api/v1/deps.py` 每个
请求构造一个工厂。
"""

from __future__ import annotations

import base64
import operator
import secrets
from collections.abc import Callable

import anyio.to_thread
from captcha.image import ImageCaptcha

from app.modules.captcha.domain.value_objects import Captcha, CaptchaCode

#: 排除易混字符（0/O、1/I/L、2/Z），它们扭曲之后连出题的人都认不出来。少这 7 个字符
#: 换来的强度损失可以忽略（4 位仍有 29^4 ≈ 70 万种，而验证码防的是自动化重试、不是穷举），
#: 无效失败却会实实在在减少。同理只用大写：比对本来就大小写不敏感，图上再混用只会让人犹豫。
_ALPHABET = "3456789ABCDEFGHJKMNPQRSTUVWXY"

#: 算术验证码支持的运算，对标 hutool MathGenerator。**不含除法**：除不尽的时候答案是小数，
#: 用户不知道该填几位。
_MATH_OPS: dict[str, Callable[[int, int], int]] = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
}

#: 图片尺寸，对齐 RuoYi 的 160x60。
_WIDTH = 160
_HEIGHT = 60


class _ImageCaptchaFactory:
    """两个工厂共用的绘图部分：把一串文本画成 PNG 的 base64。

    子类各自决定"图上画什么、答案是什么"，画的动作是同一件事。
    """

    def __init__(self) -> None:
        self._image = ImageCaptcha(width=_WIDTH, height=_HEIGHT)

    async def _render(self, text: str) -> str:
        return await anyio.to_thread.run_sync(self._render_blocking, text)

    def _render_blocking(self, text: str) -> str:
        buffer = self._image.generate(text)
        # 不带 data:image/png;base64, 前缀：前端 <img src> 自己拼。多传这 22 个字节对
        # 每天几十万次的接口没必要，而且省得前后端为"到底谁拼"来回改。
        return base64.b64encode(buffer.getvalue()).decode()


class CharCaptchaFactory(_ImageCaptchaFactory):
    """字符验证码：图上画什么，答案就是什么。对标 RuoYi 的 RandomGenerator。"""

    def __init__(self, length: int = 4) -> None:
        super().__init__()
        if length < 1:
            raise ValueError("验证码位数至少是 1")
        self._length = length

    async def create(self) -> Captcha:
        # 用 secrets 而不是 random：random 是梅森旋转，观察到足够多的输出就能推出后续序列。
        # 验证码是安全场景，必须用密码学安全的随机源。
        code = "".join(secrets.choice(_ALPHABET) for _ in range(self._length))
        return Captcha(code=CaptchaCode(code), image_base64=await self._render(code))


class MathCaptchaFactory(_ImageCaptchaFactory):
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

    async def create(self) -> Captcha:
        left, right = secrets.randbelow(self._limit), secrets.randbelow(self._limit)
        symbol = secrets.choice(list(_MATH_OPS))
        if symbol == "-" and left < right:
            # 保证结果非负：让用户填负号既不友好，也和"答案不能为空"之外的输入校验纠缠。
            left, right = right, left
        answer = str(_MATH_OPS[symbol](left, right))

        # 图上画题目，答案单独返回去存——这是算术验证码和字符验证码唯一的区别。
        question = f"{left}{symbol}{right}=?"
        return Captcha(code=CaptchaCode(answer), image_base64=await self._render(question))

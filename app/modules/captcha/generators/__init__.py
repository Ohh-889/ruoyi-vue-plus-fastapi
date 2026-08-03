"""出题：生成验证码文本，并画成一张给前端的图。

一种验证码一个模块，共同的形状和画图在 `base.py`。加一种就是加一个文件，改一种不碰另一种；
用哪一种由 `api/deps.py` 按 CAPTCHA_TYPE 选。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.captcha.generators.base import CaptchaGenerator, GeneratedCaptcha
from app.modules.captcha.generators.char import CharCaptchaGenerator
from app.modules.captcha.generators.math import MathCaptchaGenerator

__all__ = [
    "CaptchaGenerator",
    "CharCaptchaGenerator",
    "GeneratedCaptcha",
    "MathCaptchaGenerator",
]

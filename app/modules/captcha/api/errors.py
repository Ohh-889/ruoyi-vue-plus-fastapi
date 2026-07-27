"""验证码领域异常 → HTTP 的映射。

**注意这两个异常目前由登录流程触发，不是本模块的接口抛的**（`verify_captcha` 是给 auth
模块调的，见 `application/commands.py`）。映射表按**异常归属的模块**放，不按"谁抛的"，
否则同一个异常会在多个模块里各登记一份，改文案要改好几处。

400 而不是 401：验证码填错属于"请求内容不对"，还没走到身份认证那一步。也不给单独的业务码
——前端拿到它只是弹 `msg` 并换一张图，不需要走 `app/core/codes.py` 那种跨仓库流程码。
"""

from __future__ import annotations

from app.core.exceptions import ErrorMapping
from app.modules.captcha.domain.exceptions import CaptchaExpired, CaptchaMismatch

CAPTCHA_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 文案要让用户知道"重新获取"，因为这张图已经作废了，再填也不会对
    CaptchaExpired: ErrorMapping(400, "验证码已失效，请重新获取"),
    CaptchaMismatch: ErrorMapping(400, "验证码错误，请重新获取"),
}

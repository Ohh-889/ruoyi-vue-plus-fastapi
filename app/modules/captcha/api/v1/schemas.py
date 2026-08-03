"""v1 的对外契约。改这个文件就是在改 API 兼容性。

字段名沿用 RuoYi CaptchaVo 的 captchaEnabled / uuid / img（写成蛇形），
从那套前端迁过来的人不用改取值代码。

这个类型不出 `api/`。用例收发的是 `service.py` 里的 `Challenge`，两边靠下面那个
`from_challenge()` 接起来。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.modules.captcha.service import Challenge


class CaptchaResponse(BaseModel):
    """GET /auth/code 的响应体。

    这里没有放答案的字段，service 拿到的答案直接交给 repository，不经过这个类型。
    """

    captcha_enabled: bool = Field(
        description="是否开启验证码。false 时前端不显示验证码输入框，登录也不用带验证码"
    )
    uuid: str | None = Field(
        None, description="这一次验证码的标识，登录时原样带回来；关闭时为 null"
    )
    img: str | None = Field(
        None,
        description=(
            "PNG 图片的 base64，不含 data:image/png;base64, 前缀，前端自行拼接；关闭时为 null"
        ),
    )

    @classmethod
    def from_challenge(cls, challenge: Challenge | None) -> CaptchaResponse:
        """challenge 是 None 表示验证码关着，那时另外两个字段都给 null。"""
        if challenge is None:
            return cls(captcha_enabled=False)
        return cls(
            captcha_enabled=True,
            uuid=challenge.challenge_id,
            img=challenge.image_base64,
        )

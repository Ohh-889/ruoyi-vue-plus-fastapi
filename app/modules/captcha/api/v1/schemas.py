"""验证码 v1 的对外契约。

字段名沿用 RuoYi `CaptchaVo` 的 `captchaEnabled` / `uuid` / `img`（按本项目惯例写成蛇形），
好处是从 RuoYi 那套前端迁过来的人不用改取值代码。内部叫法更清楚（`challenge_id` /
`image_base64`），转换就写在这个边界上（CLAUDE.md 2.4）。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.modules.captcha.application.dto import CaptchaView


class CaptchaResponse(BaseModel):
    captcha_enabled: bool = Field(
        description="是否开启验证码。false 时前端不显示验证码输入框，登录也不用带验证码"
    )
    uuid: str | None = Field(
        None, description="这一次验证码的标识，登录时原样带回来；关闭时为 null"
    )
    img: str | None = Field(
        None,
        description=(
            "PNG 图片的 base64，**不含** `data:image/png;base64,` 前缀，前端自行拼接；关闭时为 null"
        ),
    )

    # 答案不在这里，也不可能被加进来——`CaptchaView` 里根本没有那个字段。
    @classmethod
    def from_view(cls, view: CaptchaView) -> CaptchaResponse:
        return cls(
            captcha_enabled=view.enabled,
            uuid=view.challenge_id,
            img=view.image_base64,
        )

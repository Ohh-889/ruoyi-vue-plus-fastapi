"""对外契约。**改这个文件就是在改 API 兼容性**：加可选字段可以，改字段名/类型/语义要开 v2。

字段名沿用 RuoYi `CaptchaVo` 的 `captchaEnabled` / `uuid` / `img`（按本项目惯例写成蛇形），
从 RuoYi 那套前端迁过来的人不用改取值代码。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class CaptchaResponse(BaseModel):
    """`GET /auth/code` 的响应体。

    **这里没有放答案的字段，所以接口层想漏也漏不出去。** service 拿到的答案直接交给
    repository，从不经过这个类型。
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
            "PNG 图片的 base64，**不含** `data:image/png;base64,` 前缀，前端自行拼接；关闭时为 null"
        ),
    )

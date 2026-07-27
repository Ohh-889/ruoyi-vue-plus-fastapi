"""应用层出入参。

和 API schema 分开的理由见 CLAUDE.md 2.4。这里的字段名是**内部叫法**（`challenge_id` /
`image_base64`），对外契约用的是 RuoYi 那套 `uuid` / `img`，转换写在 `api/v1/schemas.py`。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CaptchaView:
    """出验证码这个用例的返回值。

    **这里没有放答案的字段**，所以接口层想漏也漏不出去（CLAUDE.md 2.4：转换写在边界上，
    而边界上根本拿不到的东西最安全）。

    `enabled=False` 时后两个字段都是 None：验证码关掉时不生成、不写存储，只是告诉前端
    别显示输入框。
    """

    enabled: bool
    #: 这一次验证码的标识，校验时前端原样带回来
    challenge_id: str | None = None
    image_base64: str | None = None

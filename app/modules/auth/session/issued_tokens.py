"""一次签发的结果。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class IssuedTokens:
    """签发出来的两张令牌，和它们各自还有多少秒过期。

    登录和续签都返回它。两个有效期一起给出去，客户端才能提前续签；只给令牌的话它只能等
    一次 401 才知道该换了，那个失败的请求还得重放。
    """

    access_token: str
    refresh_token: str
    expires_in: int
    refresh_expires_in: int

"""令牌串、设备标识，和它们背后的服务端记录。

令牌是随机串，不是 JWT。服务端存着才算数，所以登出、改密、封号删一个 key 就立刻生效；
JWT 签发出去就收不回来，要撤销仍然得在服务端存一份黑名单，等于两套机制并存。代价是每次
请求多打一次 redis。

令牌怎么生成、怎么变成存进 redis 的那份摘要，见 `tokens.py`。

一次登录写下三条互相指着的记录，改一条要想到另外两条：

    AuthSession.refresh_digest    ─┬─ 两张令牌各自存着对方的摘要
    RefreshRecord.access_digest   ─┘
    DeviceSession                 ─── 同时存着这两个摘要，踢人靠它找到要删哪些 key

它们必须一起写、一起删，这个不变量由 `repository.py` 的 `_ISSUE_LUA` 焊在一段脚本里。
`OnlineDevice` 不是存起来的东西，是读出来拼给在线列表的一行；`IssuedTokens` 也不存，
它是签发之后交回给调用方的那两张令牌。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.auth.session.auth_session import AuthSession
from app.modules.auth.session.device_session import DeviceSession
from app.modules.auth.session.durations import (
    UNLIMITED,
    SessionPolicy,
    from_seconds,
    to_seconds,
)
from app.modules.auth.session.issued_tokens import IssuedTokens
from app.modules.auth.session.online_device import OnlineDevice
from app.modules.auth.session.refresh_record import RefreshRecord
from app.modules.auth.session.tokens import SID_BYTES, TOKEN_BYTES, digest, new_sid, new_token

__all__ = [
    "SID_BYTES",
    "TOKEN_BYTES",
    "UNLIMITED",
    "AuthSession",
    "DeviceSession",
    "IssuedTokens",
    "OnlineDevice",
    "RefreshRecord",
    "SessionPolicy",
    "digest",
    "from_seconds",
    "new_sid",
    "new_token",
    "to_seconds",
]

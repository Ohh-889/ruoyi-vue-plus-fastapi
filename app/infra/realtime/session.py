"""长连接期间复核登录状态所需的最小契约。

长连接只在握手时核一次凭据，之后几小时都不再核，所以两种传输都要定期回头问一句"这次登录
还在吗"。基础设施不认识 auth 模块，只认下面这个身份和一个校验回调，由接口层把自己模块的
异常翻译成这里的两种。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime


class SessionInvalid(Exception):
    """长连接绑定的登录会话已经结束，重连也连不上了。"""


class CredentialStale(Exception):
    """凭据不能用了，但这次登录还活着。前端换新令牌重连就行。"""


@dataclass(frozen=True, slots=True)
class RealtimePrincipal:
    """实时推送基础设施需要的最小登录身份。

    带着租户号是为了群发能按租户收口：注册表只按 user_id 存连接的话，一次群发就会把 A 租户
    的内容推给 B 租户的在线用户。
    """

    user_id: int
    tenant_id: str
    expires_at: datetime


SessionValidator = Callable[[], Awaitable[RealtimePrincipal]]

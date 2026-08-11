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

    # 注册表按它索引连接，投递也只认它。
    user_id: int
    # 群发按它收口，见 ConnectionRegistry.broadcast。
    tenant_id: str
    # 这张令牌什么时候到点。消息循环拿它精确掐断，不等下一次复核。
    #
    # `None` 表示这张令牌不设期限（签发它的那个端把两个时长都配成了 -1）。这时没有"到点"
    # 这回事，连接靠定期复核兜着：复核仍然会发现登出、被踢、账号停用。
    expires_at: datetime | None
    # 审计列 create_dept 记的是它。上行消息要写库时得靠它把审计上下文补齐，可选是因为加这个
    # 字段之前签发的会话里没有。
    dept_id: int | None = None


# 复核回调。返回最新的身份，或者抛上面那两种异常之一。由接口层用握手时那张令牌闭包好，
# 所以这一层不需要知道令牌长什么样。
SessionValidator = Callable[[], Awaitable[RealtimePrincipal]]

"""会话记录里的两个时长怎么编码。

`sys_client` 上的 `active_timeout` / `timeout` 决定这个端签出来的短令牌和长令牌各自多久过期。
两个值在登录那一刻定下来，跟着会话记录走（`AuthSession` / `RefreshRecord`）——续签请求里没有
clientId，回头查 `sys_client` 等于给每次续签加一次查库。

记录里存的是**秒数**，有三个取值要分开：

    n > 0    这个端配的时长
    0        这个端明确配了"不限"（列里的 -1，也含 0，见 `Client.access_ttl`）
    None     这条记录是加这两个字段之前写的，按全局配置算

关键是 `0` 和 `None` 不能混。混成一个之后，一个配了"永不过期"的端会被全局的
`AUTH_REFRESH_TOKEN_EXPIRE_DAYS` 管上，或者反过来，老记录被当成"不限"续出一批永远不回收的
redis key——两种都不会有人发现，因为它们在接口上一点异常都没有。

编解码收在这里而不是让仓储和用例各写一份：两边都要读同一批字段，规则散开之后，改一处就是
"续签按新规则算、签发还按旧规则写"。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

# 记录里表示"不限"的那个值。不用 None，它已经占着"老记录"的意思。
UNLIMITED = 0


@dataclass(frozen=True, slots=True)
class SessionPolicy:
    """一条会话的两个时长。`None` 表示不限。

    成对传递而不是两个参数各传各的：它们总是一起从同一个来源取出来（这次登录的那个端、
    或者这条会话登录时存下的那一份），拆开传迟早出现一个取自端、一个取自全局配置的组合。
    """

    # 短令牌（访问令牌）多久过期
    access_ttl: timedelta | None
    # 长令牌（刷新令牌）多久过期，也就是整条会话的寿命
    session_ttl: timedelta | None


def to_seconds(ttl: timedelta | None) -> int:
    """把一个时长写进会话记录。`None`（不限）存成 `UNLIMITED`。"""
    return int(ttl.total_seconds()) if ttl is not None else UNLIMITED


def from_seconds(seconds: int | None, fallback: timedelta | None) -> timedelta | None:
    """从会话记录里读出一个时长。`None` 表示不限。

    `fallback` 是全局配置，只有老记录（`seconds is None`）才会用到它。
    """
    if seconds is None:
        return fallback
    return timedelta(seconds=seconds) if seconds > 0 else None

"""令牌串和它背后的服务端记录。

令牌是随机串，不是 JWT。服务端存着才算数，所以登出、改密、封号删一个 key 就立刻生效；
JWT 签发出去就收不回来，要撤销仍然得在服务端存一份黑名单，等于两套机制并存。代价是每次
请求多打一次 redis。

存进 redis 的是令牌的 sha256，不是令牌本身。redis 的 dump、慢查询日志、误开的监控面板都
可能把 key 露出去，露出去的如果是令牌原文，看到的人直接就登进来了。摘要不加盐也不用慢
哈希：令牌是 32 字节随机串，没有字典可以拿来撞。
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime

from pydantic import BaseModel

# 32 字节即 256 位熵，urlsafe 编码后是 43 个字符。
TOKEN_BYTES = 32


def new_token() -> str:
    """签发一个新令牌。用 secrets 不是 random，后者的输出可以由几个样本反推。"""
    return secrets.token_urlsafe(TOKEN_BYTES)


def digest(token: str) -> str:
    """令牌 → 存进 redis 的那一份。"""
    return hashlib.sha256(token.encode()).hexdigest()


class AuthSession(BaseModel):
    """一次登录的服务端记录，访问令牌指向它。

    身份信息在这里存了一份副本，getUserInfo 就不用每次查库。代价是改了昵称要等换发令牌
    才生效，这是刻意的取舍。
    """

    user_id: int
    tenant_id: str
    username: str
    nickname: str
    # 部门名，操作日志的 dept_name 从这里取。登录时查一次存下来，之后每个请求都不用再查。
    # 代价是调岗之后要等换发令牌才更新，和昵称一样。
    dept_name: str = ""
    # 这次登录是从哪个端来的。存下来登出才记得出 client_key / device_type，在线会话列表
    # 也要它们；只存 client_id 的话每次都得回头查一遍 sys_client。
    # 三个都可选：老会话是在加这几个字段之前签发的，反序列化时不能因此炸掉。
    client_id: str | None = None
    client_key: str | None = None
    device_type: str | None = None
    issued_at: datetime
    # 逻辑过期时间。key 自己的 TTL 比它长得多，理由见 repository.save。
    expires_at: datetime
    # 配套刷新令牌的摘要。登出时要连它一起删，否则人已经登出了，手里的刷新令牌还能换回来。
    refresh_digest: str

    def is_expired(self, now: datetime) -> bool:
        return self.expires_at <= now


class RefreshRecord(BaseModel):
    """刷新令牌指向的记录。

    账号名、昵称不存这里：续签本来就要重新查一遍库确认账号还能用，顺手就拿到了最新的。
    客户端信息反过来必须存：续签换发的新会话要接着带上它，而续签请求里没有 clientId。
    """

    user_id: int
    tenant_id: str
    client_id: str | None = None
    client_key: str | None = None
    device_type: str | None = None
    # 配套访问令牌的摘要。续签时要把旧的那张当场作废，否则换发之后旧令牌还能继续用。
    access_digest: str

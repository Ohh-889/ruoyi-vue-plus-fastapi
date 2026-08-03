"""令牌串、设备标识，和它们背后的服务端记录。

令牌是随机串，不是 JWT。服务端存着才算数，所以登出、改密、封号删一个 key 就立刻生效；
JWT 签发出去就收不回来，要撤销仍然得在服务端存一份黑名单，等于两套机制并存。代价是每次
请求多打一次 redis。

存进 redis 的是令牌的 sha256，不是令牌本身。redis 的 dump、慢查询日志、误开的监控面板都
可能把 key 露出去，露出去的如果是令牌原文，看到的人直接就登进来了。摘要不加盐也不用慢
哈希：令牌是 32 字节随机串，没有字典可以拿来撞。

`sid` 是第三样东西：一次登录（也就是一台设备）的标识。它和令牌分开，因为令牌每次续签都换，
而"这是我手机上那次登录"必须跨续签保持同一个值——在线设备列表里的每一行认的就是它。
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel

# 32 字节即 256 位熵，urlsafe 编码后是 43 个字符。
TOKEN_BYTES = 32
# sid 比令牌短：它不是凭据，拿到别人的 sid 也做不了什么（踢人只在自己的在线索引里找）。
SID_BYTES = 24


def new_token() -> str:
    """签发一个新令牌。用 secrets 不是 random，后者的输出可以由几个样本反推。"""
    return secrets.token_urlsafe(TOKEN_BYTES)


def new_sid() -> str:
    """开一次新登录。续签时不调它，沿用旧的 sid。"""
    return secrets.token_urlsafe(SID_BYTES)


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
    # 这次登录是哪台设备。用户在别处点"下线这台"时，靠它找回这两张令牌删掉。
    # 有默认值是为了老会话：加这个字段之前签发的令牌反序列化时不能因此炸掉，它们只是
    # 在在线列表里看不见，用到过期为止。
    sid: str = ""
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
    # 续签换发的新令牌要接着挂在同一台设备下，所以这里也得存一份。
    sid: str = ""
    client_id: str | None = None
    client_key: str | None = None
    device_type: str | None = None
    # 配套访问令牌的摘要。续签时要把旧的那张当场作废，否则换发之后旧令牌还能继续用。
    access_digest: str


class DeviceSession(BaseModel):
    """一台设备当前登录成什么样，sid 指向它。

    存的是"这台设备手里是哪两张令牌"。踢人因此可以直接把那两张删掉，普通请求不用为了
    "我是不是被踢了"多读一次 redis——令牌本来就是有状态的，查不到就是 401。
    每次续签会原地改写它，指向新换发的那一对。
    """

    user_id: int
    tenant_id: str
    # 账号名。管理员查别人的在线设备时，那张列表里只有 sid 和 user_id，得有个能看的名字。
    username: str = ""
    access_digest: str
    refresh_digest: str
    client_id: str | None = None
    client_key: str | None = None
    device_type: str | None = None
    # 登录时那次请求的来源，在线列表要显示。续签不改写它们，这一行说的是"这次登录"。
    ip: str | None = None
    # IP 归属地，登录时解析一次存下来。每次展示都现查的话，一张十行的列表就是十次地址库
    # 查询，而这个值在设备的一生里不会变。
    location: str = ""
    browser: str = ""
    os: str = ""
    login_at: datetime


@dataclass(frozen=True, slots=True)
class OnlineDevice:
    """在线列表里的一条：设备记录，加上它自己那份活跃时间。

    最近活跃时间单独存一个 key，不放进 DeviceSession——它每个请求都要改写，而设备记录
    只在登录和续签时动。混在一起的话，每个请求都要把整条记录读出来再写回去。
    """

    sid: str
    device: DeviceSession
    last_seen: datetime | None

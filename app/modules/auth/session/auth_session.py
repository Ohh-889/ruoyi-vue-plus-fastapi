"""访问令牌指向的那条记录。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class AuthSession(BaseModel):
    """一次登录的服务端记录，访问令牌指向它。

    身份信息在这里存了一份副本，`/system/user/getInfo` 就不用每次查库。代价是改了昵称要等换发令牌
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
    # 部门 id，审计列 create_dept 记的是它。可选的理由和 sid 一样：加这个字段之前签发的
    # 令牌反序列化时不能因此炸掉，那些会话写出来的数据只是没有创建部门。
    dept_id: int | None = None
    # 这次登录是从哪个端来的。存下来登出才记得出 client_key / device_type，在线会话列表
    # 也要它们；只存 client_id 的话每次都得回头查一遍 sys_client。
    # 三个都可选：老会话是在加这几个字段之前签发的，反序列化时不能因此炸掉。
    client_id: str | None = None
    client_key: str | None = None
    device_type: str | None = None
    # 签发它的那个端配的两个会话时长，单位秒；`0` 表示不限，`None` 表示老会话、按全局配置算。
    # 编解码见 `session/durations.py`。
    #
    # 闲置超时在这里再存一份，是因为校验令牌那条路只读得到本记录：为了判闲置去多读一次设备
    # 记录，就是给每个请求加一次 redis。会话时长本身这条路上用不着，存它是为了让"从记录还原
    # 出签发它的那个端"这件事是完整的（`service.py` 的 `_client_of`）——还原不出来就得靠调用
    # 方补一个默认值，而那个位置上 None 的意思是"不限"，补错了就是一批永不过期的 key。
    idle_timeout_seconds: int | None = None
    session_ttl_seconds: int | None = None
    issued_at: datetime
    # 逻辑过期时间。key 自己的 TTL 比它长得多，理由见 repository.save。
    expires_at: datetime
    # 配套刷新令牌的摘要。登出时要连它一起删，否则人已经登出了，手里的刷新令牌还能换回来。
    refresh_digest: str
    # 签发这一刻算出来的授权。放这里，请求路径上判权限就不用查库。
    #
    # 代价是改完授权要等下一次续签才生效，窗口就是访问令牌的有效期。这和昵称、部门那几个
    # 副本是同一个取舍，只是过期窗口短得多——续签每隔一个访问令牌有效期就会重算一遍。
    #
    # 两个都可选：加这两个字段之前签发的令牌反序列化时不能因此炸掉，那些会话在续签之前
    # 判什么权限都不通过，等于被降级成只能访问不设防的接口。
    permissions: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)

    def is_expired(self, now: datetime) -> bool:
        return self.expires_at <= now

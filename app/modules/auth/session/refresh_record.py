"""刷新令牌指向的那条记录。"""

from __future__ import annotations

from pydantic import BaseModel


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
    # 签发它的那个端配的两个会话时长，单位秒；`0` 表示不限，`None` 表示老记录、按全局配置算。
    # 编解码见 `session/durations.py`。
    #
    # 续签换发的令牌照着这一份签，不回头查 `sys_client`：续签请求里没有 clientId，而且改那
    # 两列只该对之后的新登录生效——已经在线的会话不会中途换一套时长。
    idle_timeout_seconds: int | None = None
    session_ttl_seconds: int | None = None
    # 配套访问令牌的摘要。续签时要把旧的那张当场作废，否则换发之后旧令牌还能继续用。
    access_digest: str

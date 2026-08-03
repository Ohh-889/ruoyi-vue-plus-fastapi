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
    # 配套访问令牌的摘要。续签时要把旧的那张当场作废，否则换发之后旧令牌还能继续用。
    access_digest: str

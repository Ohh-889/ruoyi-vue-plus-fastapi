"""sid 指向的那条记录：一台设备当前登录成什么样。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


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
    # 这台设备登录时，签发它的那个端配的会话时长（`sys_client` 的 active_timeout / timeout）。
    #
    # 存在这里而不是每次回头查 sys_client：续签和读在线列表都拿不到 clientId，而判闲置
    # 是读列表时对每一台都要做的事，回查等于一张十行的列表查十次库。
    #
    # 单位是秒。`0` 表示不限（客户端那边的 -1 / 0 到这里已经归一），`None` 表示这条记录是
    # 加这两个字段之前写的，按全局配置算——两者必须分得开，否则一个配了"永不闲置超时"的端
    # 会被全局的闲置阈值管上。
    #
    # 跟着"这次登录"走，续签原样带过去：改了 sys_client 只对之后的**新登录**生效，已经在线
    # 的会话不会中途换一套时长。sa-token 同理，时长是登录那一刻定下的。
    idle_timeout_seconds: int | None = None
    session_ttl_seconds: int | None = None
    # 登录时那次请求的来源，在线列表要显示。续签不改写它们，这一行说的是"这次登录"。
    ip: str | None = None
    # IP 归属地，登录时解析一次存下来。每次展示都现查的话，一张十行的列表就是十次地址库
    # 查询，而这个值在设备的一生里不会变。
    location: str = ""
    browser: str = ""
    os: str = ""
    login_at: datetime

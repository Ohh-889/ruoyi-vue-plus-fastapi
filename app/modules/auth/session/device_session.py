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
    # 部门名，在线列表要显示。和 username 一样是登录时复制的一份，调岗要等换发令牌才更新。
    # 加这个字段之前签发的老会话反序列化时不能因此炸掉，它们这一列是空的。
    dept_name: str = ""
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

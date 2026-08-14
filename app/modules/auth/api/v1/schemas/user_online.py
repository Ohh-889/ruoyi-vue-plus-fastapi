"""在线会话列表的一行。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.auth.session import AuthSession, OnlineDevice


class UserOnline(BaseModel):
    """一条当前在线会话记录。

    字段名沿用 RuoYi 的 `SysUserOnline`，那边它是从 Redis 会话复制出来的视图，不是表。
    `tokenId` 在这里只是不透明的会话标识，绝不能放能直接用来认证的令牌明文。
    """

    model_config = ConfigDict(populate_by_name=True)

    token_id: str = Field(alias="tokenId", description="不透明的会话标识")
    dept_name: str | None = Field(None, alias="deptName", description="部门名称")
    username: str = Field(alias="userName", description="用户账号")
    client_key: str | None = Field(None, alias="clientKey", description="客户端标识")
    device_type: str | None = Field(None, alias="deviceType", description="设备类型")
    ip_address: str | None = Field(None, alias="ipaddr", description="登录IP地址")
    login_location: str | None = Field(None, alias="loginLocation", description="登录地址")
    browser: str | None = Field(None, description="浏览器类型")
    os: str | None = Field(None, description="操作系统")
    login_time: int = Field(alias="loginTime", description="登录时间，Unix毫秒时间戳")
    # RuoYi 的在线列表是管理员看别人，下面两个字段它没有。
    last_seen_time: int | None = Field(
        None,
        alias="lastSeenTime",
        description="最近活跃时间，Unix毫秒时间戳。关掉 AUTH_TRACK_LAST_SEEN 时恒为登录时间",
    )
    # 用户看自己时必须标出哪台是本机，不然"下线这台"点下去的第一个后果可能是把自己踢了。
    is_current: bool = Field(False, alias="isCurrent", description="是否为当前这台设备")

    @classmethod
    def from_device(cls, online: OnlineDevice, me: AuthSession | None = None) -> UserOnline:
        """`me` 是发起这次查询的人，用来标出本机；管理员查别人的会话时不传。"""
        device = online.device
        return cls(
            token_id=online.sid,
            # 取会话上存的那份，不是查询者自己的部门：管理端列表里每一行是不同的人。
            # 加 dept_name 之前签发的老会话这一列是空的，显示成 null。
            dept_name=device.dept_name or None,
            username=device.username,
            client_key=device.client_key,
            device_type=device.device_type,
            ip_address=device.ip,
            login_location=device.location or None,
            browser=device.browser or None,
            os=device.os or None,
            login_time=_millis(device.login_at),
            last_seen_time=_millis(online.last_seen) if online.last_seen else None,
            is_current=me is not None and online.sid == me.sid,
        )


def _millis(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)

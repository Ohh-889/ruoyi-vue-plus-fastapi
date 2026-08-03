"""在线列表里的一行。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.modules.auth.session.device_session import DeviceSession


@dataclass(frozen=True, slots=True)
class OnlineDevice:
    """在线列表里的一条：设备记录，加上它自己那份活跃时间。

    最近活跃时间单独存一个 key，不放进 DeviceSession——它每个请求都要改写，而设备记录
    只在登录和续签时动。混在一起的话，每个请求都要把整条记录读出来再写回去。
    """

    sid: str
    device: DeviceSession
    last_seen: datetime | None

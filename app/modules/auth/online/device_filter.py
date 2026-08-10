"""在线会话列表的查询条件。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DeviceFilter:
    """在线会话列表筛什么。分页不在这里，用例另收一个 `PageWindow`。"""

    ip: str | None = None
    username: str | None = None

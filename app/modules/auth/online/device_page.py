"""在线会话列表的查询结果。"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.auth.session import OnlineDevice


@dataclass(frozen=True, slots=True)
class DevicePage:
    """筛选分页之后的一页在线会话。

    `total` 是筛完的总条数，不是这一页的条数。分页控件要靠它算出一共有几页。
    """

    records: list[OnlineDevice]
    total: int

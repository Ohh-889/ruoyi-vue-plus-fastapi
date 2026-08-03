"""在线会话列表的查询条件和结果。

对外那张表长什么样在 `api/v1/schemas/user_online.py`，这里只有用例自己要的形状。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.auth.session import OnlineDevice


@dataclass(frozen=True, slots=True)
class DeviceFilter:
    """在线会话列表筛什么、取第几页。

    分页那两个字段和 `core.pagination.PageQuery` 重复了一遍。那个模型是对外的查询参数，
    字段名对齐前端表格组件，用例不该长在它上面。
    """

    ip: str | None = None
    username: str | None = None
    current: int = 1
    size: int = 10

    @property
    def offset(self) -> int:
        return (self.current - 1) * self.size


@dataclass(frozen=True, slots=True)
class DevicePage:
    """筛选分页之后的一页在线会话。

    `total` 是筛完的总条数，不是这一页的条数。分页控件要靠它算出一共有几页。
    """

    records: list[OnlineDevice]
    total: int

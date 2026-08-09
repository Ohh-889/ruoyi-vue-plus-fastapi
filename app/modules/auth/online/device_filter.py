"""在线会话列表的查询条件。"""

from __future__ import annotations

from dataclasses import dataclass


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

"""角色列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class RoleCriteria:
    """角色列表支持的筛选条件，字段语义与传输协议无关。

    `role_name` 和 `role_key` 是模糊匹配，`role_id` 和 `status` 是等值匹配，和 RuoYi
    `buildQueryWrapper` 一致。
    """

    role_id: int | None = None
    role_name: str | None = None
    role_key: str | None = None
    status: Status | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()

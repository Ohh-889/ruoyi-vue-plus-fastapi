"""租户套餐列表的查询条件。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class TenantPackageCriteria:
    """套餐列表支持的筛选条件，字段语义与传输协议无关。

    只有两项，和 RuoYi `SysTenantPackageServiceImpl.buildQueryWrapper` 一致：名称模糊、状态
    等值。创建时间区间是这边加的，列表页那个日期控件对每张表都发同一对参数。
    """

    package_name: str | None = None
    status: Status | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()

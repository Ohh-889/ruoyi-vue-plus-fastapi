"""字典类型列表和字典数据列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem


@dataclass(frozen=True, slots=True)
class DictTypeCriteria:
    """字典类型列表支持的筛选条件，字段语义与传输协议无关。

    名称和类型都是模糊匹配，和 RuoYi `buildQueryWrapper` 一致。
    """

    dict_name: str | None = None
    dict_type: str | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()


@dataclass(frozen=True, slots=True)
class DictDataCriteria:
    """字典数据列表支持的筛选条件。

    `dict_type` 是等值匹配：字典管理页是先选中一个类型再看它下面的数据，模糊匹配会把
    `sys_notice_type` 和 `sys_notice_status` 混在一起。标签是模糊匹配，排序号是等值。
    """

    dict_type: str | None = None
    dict_label: str | None = None
    dict_sort: int | None = None
    sort: tuple[SortItem, ...] = ()

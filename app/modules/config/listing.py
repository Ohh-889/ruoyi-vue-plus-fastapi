"""参数配置列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.modules.config.constants import ConfigType


@dataclass(frozen=True, slots=True)
class ConfigCriteria:
    """参数列表支持的筛选条件，字段语义与传输协议无关。

    名称和键名是模糊匹配，是否内置是等值匹配，和 RuoYi `buildQueryWrapper` 一致。
    """

    config_name: str | None = None
    config_key: str | None = None
    config_type: ConfigType | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()

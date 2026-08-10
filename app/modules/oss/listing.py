"""文件列表和存储配置列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.modules.oss.constants import ConfigStatus


@dataclass(frozen=True, slots=True)
class OssCriteria:
    """文件列表支持的筛选条件，字段语义与传输协议无关。

    文件名和原名是模糊匹配，其余等值，和 RuoYi `buildQueryWrapper` 一致。
    """

    file_name: str | None = None
    original_name: str | None = None
    file_suffix: str | None = None
    url: str | None = None
    service: str | None = None
    create_by: int | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()


@dataclass(frozen=True, slots=True)
class OssConfigCriteria:
    """存储配置列表支持的筛选条件。"""

    config_key: str | None = None
    bucket_name: str | None = None
    status: ConfigStatus | None = None
    sort: tuple[SortItem, ...] = ()

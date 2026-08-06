"""公告列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.modules.notice.constants import NoticeStatus, NoticeType


@dataclass(frozen=True, slots=True)
class NoticeCriteria:
    """公告列表支持的筛选条件，字段语义与传输协议无关。

    `notice_title` 是模糊匹配，类型和状态是等值匹配，和 RuoYi `buildQueryWrapper` 一致。

    `create_by_name` 是创建人的**账号名**，不是公告表上的列：用例先拿它换成用户 id 再交给
    仓储，仓储不认这个字段。
    """

    notice_title: str | None = None
    notice_type: NoticeType | None = None
    status: NoticeStatus | None = None
    create_by_name: str | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()

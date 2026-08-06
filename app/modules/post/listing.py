"""岗位列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class PostCriteria:
    """岗位列表支持的筛选条件，字段语义与传输协议无关。

    部门有两种筛法：`dept_id` 只要这一个部门的岗位，`belong_dept_id` 要连子部门一起。两个都
    给了以 `dept_id` 为准，和 RuoYi 一致。`belong_dept_id` 由用例先展开成一串部门 id 再交给
    仓储，仓储不认这个字段。
    """

    post_code: str | None = None
    post_category: str | None = None
    post_name: str | None = None
    status: Status | None = None
    dept_id: int | None = None
    belong_dept_id: int | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()

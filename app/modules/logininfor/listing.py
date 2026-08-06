"""登录日志列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.modules.logininfor.constants import LoginStatus


@dataclass(frozen=True, slots=True)
class LoginInfoCriteria:
    """列表支持的筛选条件，字段语义与传输协议无关。

    `ipaddr` 和 `user_name` 是模糊匹配，状态是等值匹配，和 RuoYi `selectPageLogininforList`
    一致。账号名模糊匹配是有意的：这张表记的就是"有人用这个名字试过登录"，查"所有以 admin
    开头的尝试"正是排查爆破时要做的事。
    """

    ipaddr: str | None = None
    user_name: str | None = None
    status: LoginStatus | None = None
    logged_from: datetime | None = None
    logged_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()

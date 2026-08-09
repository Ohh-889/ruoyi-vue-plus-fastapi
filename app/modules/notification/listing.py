"""列表查询条件。

单独一个模块是为了接口层、用例和仓储都能 import 它 —— 放 service 里的话 repository 拿不到
（service 已经 import 了 repository，反过来就成环）。理由和 `notice/listing.py` 一样。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.modules.notification.constants import ActionState, Category, MsgStatus


@dataclass(frozen=True, slots=True)
class InboxCriteria:
    """收件箱列表的筛选条件。

    这里**没有 user_id**：它永远来自 CurrentUserDep，不经过筛选条件，也不出现在任何接口
    签名里。收件箱三张表不带 tenant_id（见 models.py），user_id 这道闸是唯一的越权防线，
    所以它不能是"调用方可以传的一个参数"。
    """

    category: Category | None = None
    # 紧急区块用：面板顶部单开一块 priority=urgent 且未读的，最多几条。
    # 这样既突出了紧急项，又不用把优先级塞进主列表的排序里（那会让翻页错位）。
    priority: str | None = None
    # None 表示不限；True 只看未读；False 只看已读
    unread: bool | None = None
    action_state: ActionState | None = None
    # 只看还没被用户移除的。默认 True —— 移除过的不该再出现在列表里
    include_dismissed: bool = False
    sort: tuple[SortItem, ...] = ()


@dataclass(frozen=True, slots=True)
class MsgCriteria:
    """管理端消息列表的筛选条件。"""

    title: str | None = None
    category: Category | None = None
    status: MsgStatus | None = None
    create_by: int | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()

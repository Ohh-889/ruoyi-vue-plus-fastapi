"""用户列表的查询条件和用例结果。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class UserListFilter:
    """用户列表支持的筛选条件，字段语义与传输协议无关。

    不含分页：翻页由调用方另传 `PageWindow`。导出要按同一套条件一页页扫完整张表，条件和
    窗口混在一个对象里的话，每翻一页都得把筛选条件整个复制一遍。
    """

    user_id: int | None = None
    dept_id: int | None = None
    username: str | None = None
    nickname: str | None = None
    phone: str | None = None
    status: Status | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    user_ids: tuple[int, ...] = ()
    exclude_user_ids: tuple[int, ...] = ()
    # 分配角色的两个列表页靠这两条筛。分成两个字段而不是一个 role_id 加一个开关，是因为
    # "挂着 3 号角色"和"没挂 3 号角色"各自成立，同时给两个不同的角色也说得通。
    in_role: int | None = None
    not_in_role: int | None = None
    sort: tuple[SortItem, ...] = ()


@dataclass(frozen=True, slots=True)
class UserListItem:
    """管理端用户列表的一行，不暴露密码和 ORM 实体。"""

    id: int
    tenant_id: str
    dept_id: int | None
    username: str
    nickname: str
    user_type: str
    email: str | None
    phone: str | None
    sex: str
    avatar: int | None
    status: str
    login_ip: str | None
    login_date: datetime | None
    remark: str | None
    created_at: datetime
    dept_name: str

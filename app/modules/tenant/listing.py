"""租户列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class TenantCriteria:
    """租户列表支持的筛选条件，字段语义与传输协议无关。

    联系人、企业名称、域名是模糊匹配，其余等值，和 RuoYi `buildQueryWrapper` 一致。

    RuoYi 还有一条按过期时间等值筛的条件，这里没迁：`expire_time` 精确到秒，等值命中的概率
    是零，那个输入框在管理页上填了永远查不出东西。
    """

    tenant_id: str | None = None
    contact_user_name: str | None = None
    contact_phone: str | None = None
    company_name: str | None = None
    license_number: str | None = None
    address: str | None = None
    intro: str | None = None
    domain: str | None = None
    package_id: int | None = None
    account_count: int | None = None
    status: Status | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()

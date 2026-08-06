"""操作日志列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.pagination import SortItem


@dataclass(frozen=True, slots=True)
class OperLogCriteria:
    """列表支持的筛选条件，字段语义与传输协议无关。

    标题、操作人、主机地址是模糊匹配，业务类型和状态是等值匹配，和 RuoYi `buildQueryWrapper`
    一致。`business_type` 和 `business_types` 同时给的时候两个条件都拼上（RuoYi 也是），前端
    只会传其中一个。

    `business_type` / `status` 是表里存的那个数字，不是采集端的 `BusinessType` 枚举：可筛的
    取值来自前端的 sys_oper_type 字典，那张字典里有本项目根本不产的码（8 生成代码），把入参
    反查成枚举会让一个合法的筛选变成 422，而正确答案是"查不到"。
    """

    title: str | None = None
    oper_name: str | None = None
    oper_ip: str | None = None
    business_type: int | None = None
    business_types: tuple[int, ...] = ()
    status: int | None = None
    oper_from: datetime | None = None
    oper_to: datetime | None = None
    sort: tuple[SortItem, ...] = ()

"""客户端列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，`repository.py`
拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.pagination import SortItem
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class ClientCriteria:
    """客户端列表支持的筛选条件，字段语义与传输协议无关。

    三项都是等值匹配，和 RuoYi `buildQueryWrapper` 一致。

    RuoYi 还有一条按客户端秘钥等值筛的条件，这里没迁：管理页没有这个输入框，留着等于给出一个
    能逐个验证秘钥猜测的接口。前端照旧带这个参数不会报错，只是不生效。
    """

    client_id: str | None = None
    client_key: str | None = None
    status: Status | None = None
    sort: tuple[SortItem, ...] = ()

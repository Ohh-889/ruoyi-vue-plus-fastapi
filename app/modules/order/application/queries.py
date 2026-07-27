"""读用例。

这里走仓储再转 DTO，是因为订单存在 redis 里、就这一个查法。**接了数据库之后，列表和报表
类查询应该直接写 SQL 返回 DTO，不要为了对称先查出聚合再拆开**（CLAUDE.md 2.3）——
聚合是为了守写操作的不变量，读路径套上它只会白白多几次 join。
"""

from __future__ import annotations

from app.modules.order.application.dto import OrderView
from app.modules.order.application.mappers import to_view
from app.modules.order.domain.exceptions import OrderNotFound
from app.modules.order.domain.repositories import OrderRepository


async def get_order(serial: str, *, repo: OrderRepository) -> OrderView:
    order = await repo.get(serial)
    if order is None:
        raise OrderNotFound(serial)
    return to_view(order)

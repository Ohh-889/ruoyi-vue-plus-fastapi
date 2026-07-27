"""仓储接口。

**只描述领域需要什么，不描述数据库能做什么。** 这里没有 `filter`、没有 `session`、
没有分页参数——那些是查询和持久化的关注点，泄漏进来就等于让领域层知道了自己被存在哪。

用 `Protocol` 而不是 ABC：实现方不需要 import 这个文件、不需要继承，依赖方向天然是
基础设施 → 领域。和 `core/operlog` 的 `LogSink` 是同一个套路。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.modules.order.domain.entities import Order


@runtime_checkable
class OrderRepository(Protocol):
    async def get(self, serial: str) -> Order | None:
        """按单号取订单，不存在返回 None（抛不抛 404 是上层的事）。"""
        ...

    async def save(self, order: Order) -> None:
        """插入或覆盖。仓储不区分新增和更新，那是存储实现的细节。"""
        ...

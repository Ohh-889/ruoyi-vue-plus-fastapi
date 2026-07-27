"""仓储实现：把订单存进 redis。

**这是骨架里的临时实现。** 真实项目的订单必须落库——redis 没有事务隔离、没有二级索引，
也不适合做"查某个客户最近 30 天的订单"。等接了数据库，在这里加一个 `DbOrderRepository`
实现同一个 Protocol，领域层和应用层一行都不用改，只有 `api/v1/deps.py` 那行装配要换。

这里也是**实体 ↔ 存储结构**转换的唯一位置。实体不为了序列化让步（不加 `model_config`、
不继承 ORM 基类），代价就是这个文件要手写两个方向的映射——这个代价是想要的：
存储结构以后怎么变，都传不到领域层。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from app.infra.redis import PrefixedRedis
from app.modules.order.domain.entities import Order, OrderLine, OrderStatus
from app.modules.order.domain.value_objects import Money

_KEY_NAMESPACE = "order"


class RedisOrderRepository:
    """实现 `domain.repositories.OrderRepository`。

    **注意 last-write-wins**：两个请求同时改同一张订单，后写的会覆盖先写的。当前接口都是
    先读后写的短事务，且支付/取消都有状态机拦着（第二次操作会撞上 OrderStateConflict），
    实际影响有限；换成数据库实现时用行锁或乐观锁版本号解决，不要在这里造分布式锁。
    """

    def __init__(self, redis: PrefixedRedis, *, ttl: timedelta = timedelta(days=7)) -> None:
        self._redis = redis
        # 骨架 demo 给个过期时间，免得把 redis 撑满；真落库时没有这个概念
        self._ttl = ttl

    async def get(self, serial: str) -> Order | None:
        data = await self._redis.get_json(self._key(serial))
        if data is None:
            return None
        return self._to_entity(data)

    async def save(self, order: Order) -> None:
        await self._redis.set_json(self._key(order.serial), self._to_payload(order), ex=self._ttl)

    def _key(self, serial: str) -> str:
        return f"{_KEY_NAMESPACE}:{serial}"

    def _to_payload(self, order: Order) -> dict[str, Any]:
        """金额存字符串：JSON 的 number 是双精度浮点，Decimal 存成 number 就已经丢精度了。"""
        return {
            "serial": order.serial,
            "customer_id": order.customer_id,
            "status": order.status.value,
            "created_at": order.created_at.isoformat(),
            "paid_at": order.paid_at.isoformat() if order.paid_at else None,
            "cancelled_at": order.cancelled_at.isoformat() if order.cancelled_at else None,
            "cancel_reason": order.cancel_reason,
            "lines": [
                {
                    "sku": line.sku,
                    "name": line.name,
                    "unit_price": str(line.unit_price.amount),
                    "currency": line.unit_price.currency,
                    "quantity": line.quantity,
                }
                for line in order.lines
            ],
        }

    def _to_entity(self, data: dict[str, Any]) -> Order:
        """直接构造而不走 `Order.place`：那是"下单"这个业务动作，会追加领域事件、
        会校验下单时才有意义的规则。从存储还原一张已经存在的订单不是在下单。"""
        return Order(
            serial=data["serial"],
            customer_id=data["customer_id"],
            lines=tuple(
                OrderLine(
                    sku=line["sku"],
                    name=line["name"],
                    unit_price=Money(Decimal(line["unit_price"]), line["currency"]),
                    quantity=line["quantity"],
                )
                for line in data["lines"]
            ),
            created_at=datetime.fromisoformat(data["created_at"]),
            status=OrderStatus(data["status"]),
            paid_at=_parse_time(data["paid_at"]),
            cancelled_at=_parse_time(data["cancelled_at"]),
            cancel_reason=data["cancel_reason"],
        )


def _parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None

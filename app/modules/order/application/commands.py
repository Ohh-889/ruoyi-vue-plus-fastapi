"""写用例。**一个用例就是一个事务边界。**

每个函数的形状都一样：取聚合 → 调领域方法 → 存回 → 发事件 → 转 DTO。
用例里没有 `if order.status == ...` 这类判断——那些全在聚合里，这里只负责编排。
一旦发现要在这个文件里写业务规则，说明规则该往领域层挪了。

依赖用关键字参数显式传进来，不在函数体里 `get_xxx()` 拿单例：这样单测不用 mock 任何全局
状态，接口层则通过 Depends 注入实现（见 `api/v1/deps.py`）。
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.modules.order.application.dto import OrderView, PlaceOrderInput
from app.modules.order.application.mappers import to_view
from app.modules.order.domain.entities import Order, OrderLine
from app.modules.order.domain.exceptions import OrderNotFound
from app.modules.order.domain.ports import SerialGenerator
from app.modules.order.domain.repositories import OrderRepository
from app.modules.order.domain.value_objects import Money


def _now() -> datetime:
    # 单独抽出来，测试里换掉它就能伪造时间；领域层只接收传进去的时刻，自己不读时钟
    return datetime.now(UTC)


async def place_order(
    data: PlaceOrderInput,
    *,
    repo: OrderRepository,
    serials: SerialGenerator,
) -> OrderView:
    """下单。

    单号在**进领域之前**拿好：发号要访问外部资源，而聚合的构造必须是纯的，
    否则 `Order.place` 就没法在单测里脱离 IO 跑。
    """
    lines = tuple(
        OrderLine(
            sku=item.sku,
            name=item.name,
            unit_price=Money(item.unit_price),
            quantity=item.quantity,
        )
        for item in data.lines
    )
    serial = await serials.next()
    order = Order.place(
        serial=serial,
        customer_id=data.customer_id,
        lines=lines,
        now=_now(),
    )

    await repo.save(order)
    _publish(order)
    return to_view(order)


async def pay_order(serial: str, *, repo: OrderRepository) -> OrderView:
    order = await _load(serial, repo=repo)
    order.pay(now=_now())

    await repo.save(order)
    _publish(order)
    return to_view(order)


async def cancel_order(serial: str, reason: str, *, repo: OrderRepository) -> OrderView:
    order = await _load(serial, repo=repo)
    order.cancel(reason, now=_now())

    await repo.save(order)
    _publish(order)
    return to_view(order)


async def _load(serial: str, *, repo: OrderRepository) -> Order:
    """仓储返回 None 表示"没有"，把它翻译成领域异常是**应用层**的活儿：
    仓储不该替调用方决定找不到算不算错误（有些用例找不到是正常的）。"""
    order = await repo.get(serial)
    if order is None:
        raise OrderNotFound(serial)
    return order


def _publish(order: Order) -> None:
    """事件在**存完之后**取走发布。

    现在只是清空，等接了事件总线（`core/eventbus` 的 Protocol + infra 实现）再把它们投出去。
    先留这一步是因为"什么时候发"比"发到哪"更容易搞错：存之前发，事务回滚了消息已经出去了。
    """
    order.pull_events()

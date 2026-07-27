"""订单模块测试用的替身。

`InMemoryOrderRepository` **不继承任何东西**就满足了 `OrderRepository`——这正是端口用
Protocol 而不是 ABC 的好处：测试替身和生产实现都不需要 import 领域层的基类。
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest

from app.modules.order.domain.entities import Order, OrderLine
from app.modules.order.domain.value_objects import Money


class InMemoryOrderRepository:
    def __init__(self) -> None:
        self.saved: dict[str, Order] = {}

    async def get(self, serial: str) -> Order | None:
        return self.saved.get(serial)

    async def save(self, order: Order) -> None:
        self.saved[order.serial] = order


class StubSerialGenerator:
    """按顺序发固定的号，测试里断言单号就不用猜。"""

    def __init__(self, *serials: str) -> None:
        self._serials: Iterator[str] = iter(serials or ("ORD20250727000001",))

    async def next(self) -> str:
        return next(self._serials)


def make_line(sku: str = "SKU-1", price: str = "12.50", quantity: int = 2) -> OrderLine:
    return OrderLine(
        sku=sku, name=f"商品 {sku}", unit_price=Money(Decimal(price)), quantity=quantity
    )


@pytest.fixture
def repo() -> InMemoryOrderRepository:
    return InMemoryOrderRepository()


@pytest.fixture
def serials() -> StubSerialGenerator:
    return StubSerialGenerator()

"""应用层测试：用内存仓储，不碰 redis。

用例只做编排，所以这里验证的是"编排对不对"（有没有存、返回的 DTO 对不对、找不到时抛什么），
业务规则本身已经在领域层测过了，不在这里重复断言。
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.modules.order.application import commands, queries
from app.modules.order.application.dto import OrderLineInput, PlaceOrderInput
from app.modules.order.domain.exceptions import OrderNotFound, OrderStateConflict
from tests.modules.order.conftest import InMemoryOrderRepository, StubSerialGenerator


def an_order(customer_id: str = "C-1") -> PlaceOrderInput:
    return PlaceOrderInput(
        customer_id=customer_id,
        lines=(OrderLineInput(sku="SKU-1", name="商品", unit_price=Decimal("12.50"), quantity=2),),
    )


async def test_placing_an_order_persists_it_and_returns_the_view(
    repo: InMemoryOrderRepository, serials: StubSerialGenerator
) -> None:
    view = await commands.place_order(an_order(), repo=repo, serials=serials)

    assert view.serial == "ORD20250727000001"
    assert view.total == Decimal("25.00")
    assert repo.saved[view.serial].customer_id == "C-1"


async def test_the_serial_comes_from_the_generator_port(
    repo: InMemoryOrderRepository,
) -> None:
    view = await commands.place_order(
        an_order(), repo=repo, serials=StubSerialGenerator("ORD-CUSTOM")
    )

    assert view.serial == "ORD-CUSTOM"


async def test_paying_an_order_updates_the_stored_state(
    repo: InMemoryOrderRepository, serials: StubSerialGenerator
) -> None:
    placed = await commands.place_order(an_order(), repo=repo, serials=serials)

    view = await commands.pay_order(placed.serial, repo=repo)

    assert view.status == "paid"
    assert view.paid_at is not None


async def test_paying_an_unknown_order_raises_order_not_found(
    repo: InMemoryOrderRepository,
) -> None:
    with pytest.raises(OrderNotFound):
        await commands.pay_order("ORD-NOPE", repo=repo)


async def test_cancelling_a_paid_order_surfaces_the_domain_conflict(
    repo: InMemoryOrderRepository, serials: StubSerialGenerator
) -> None:
    placed = await commands.place_order(an_order(), repo=repo, serials=serials)
    await commands.pay_order(placed.serial, repo=repo)

    with pytest.raises(OrderStateConflict):
        await commands.cancel_order(placed.serial, "用户取消", repo=repo)


async def test_querying_an_unknown_order_raises_order_not_found(
    repo: InMemoryOrderRepository,
) -> None:
    with pytest.raises(OrderNotFound):
        await queries.get_order("ORD-NOPE", repo=repo)

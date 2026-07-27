"""领域层单测：**不起 app、不连 IO、没有一个 await**。

做不到这一点就说明领域层漏了框架依赖，该回去修架构而不是在测试里补 mock（CLAUDE.md 5）。
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.modules.order.domain.entities import Order, OrderStatus
from app.modules.order.domain.exceptions import InvalidOrder, OrderStateConflict
from app.modules.order.domain.value_objects import Money
from tests.modules.order.conftest import make_line

NOW = datetime(2025, 7, 27, 10, 0, tzinfo=UTC)


def place(**overrides) -> Order:
    kwargs = {
        "serial": "ORD20250727000001",
        "customer_id": "C-1",
        "lines": (make_line(),),
        "now": NOW,
    }
    return Order.place(**{**kwargs, **overrides})


# --- 下单 -------------------------------------------------------------------


def test_total_is_the_sum_of_line_subtotals() -> None:
    order = place(lines=(make_line("A", "12.50", 2), make_line("B", "3.00", 1)))

    assert order.total == Money(Decimal("28.00"))


def test_placing_an_order_without_lines_is_rejected() -> None:
    with pytest.raises(InvalidOrder, match="至少要有一行"):
        place(lines=())


def test_the_same_sku_cannot_appear_in_two_lines() -> None:
    with pytest.raises(InvalidOrder, match="不能出现在多行"):
        place(lines=(make_line("A"), make_line("A")))


def test_placing_an_order_records_a_domain_event() -> None:
    order = place()

    assert order.pull_events() == ("order.placed",)


def test_pulling_events_clears_them() -> None:
    order = place()
    order.pull_events()

    assert order.pull_events() == ()


# --- 支付 -------------------------------------------------------------------


def test_paying_a_pending_order_marks_it_paid() -> None:
    order = place()
    order.pay(now=NOW)

    assert order.status is OrderStatus.PAID
    assert order.paid_at == NOW


def test_paying_twice_is_rejected() -> None:
    order = place()
    order.pay(now=NOW)

    with pytest.raises(OrderStateConflict, match="不能支付"):
        order.pay(now=NOW)


def test_a_cancelled_order_cannot_be_paid() -> None:
    order = place()
    order.cancel("用户取消", now=NOW)

    with pytest.raises(OrderStateConflict):
        order.pay(now=NOW)


# --- 取消 -------------------------------------------------------------------


def test_cancelling_a_pending_order_records_the_reason() -> None:
    order = place()
    order.cancel("用户取消", now=NOW)

    assert order.status is OrderStatus.CANCELLED
    assert order.cancel_reason == "用户取消"


def test_a_paid_order_must_go_through_refund_instead_of_cancel() -> None:
    order = place()
    order.pay(now=NOW)

    with pytest.raises(OrderStateConflict, match="退款"):
        order.cancel("用户取消", now=NOW)


def test_cancelling_requires_a_reason() -> None:
    order = place()

    with pytest.raises(InvalidOrder, match="原因"):
        order.cancel("", now=NOW)


# --- 金额 -------------------------------------------------------------------


def test_money_rejects_float_to_avoid_binary_rounding() -> None:
    with pytest.raises(InvalidOrder, match="必须是 Decimal"):
        Money(0.1)  # type: ignore[arg-type]


def test_money_rejects_negative_amounts() -> None:
    with pytest.raises(InvalidOrder, match="不能为负"):
        Money(Decimal("-1"))


def test_money_is_quantized_to_two_places() -> None:
    assert Money(Decimal("1.005")).amount == Decimal("1.01")


def test_adding_different_currencies_is_rejected() -> None:
    with pytest.raises(InvalidOrder, match="币种不一致"):
        Money(Decimal("1"), "CNY") + Money(Decimal("1"), "USD")


def test_line_quantity_must_be_positive() -> None:
    with pytest.raises(InvalidOrder, match="数量必须大于 0"):
        make_line(quantity=0)

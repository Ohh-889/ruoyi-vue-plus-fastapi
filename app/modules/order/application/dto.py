"""应用层出入参。

和 API schema 分开是**刻意的**（CLAUDE.md 2.4）：schema 是对外契约，改字段名就是破坏兼容；
DTO 是用例的参数表，和传输协议无关——定时任务、CLI、消息消费者调同一个用例时不该被迫构造
一个 Pydantic 请求体。用 dataclass 而不是 BaseModel，也是为了让这一层不依赖 web 框架的类型。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class OrderLineInput:
    sku: str
    name: str
    unit_price: Decimal
    quantity: int


@dataclass(frozen=True, slots=True)
class PlaceOrderInput:
    customer_id: str
    lines: tuple[OrderLineInput, ...]


@dataclass(frozen=True, slots=True)
class OrderLineView:
    sku: str
    name: str
    unit_price: Decimal
    quantity: int
    subtotal: Decimal


@dataclass(frozen=True, slots=True)
class OrderView:
    """用例的返回值。**不要直接把 Order 实体返回给接口层**——那样接口层就能调
    `order.pay()`，绕开用例改状态，事务边界也就没了。"""

    serial: str
    customer_id: str
    status: str
    total: Decimal
    currency: str
    lines: tuple[OrderLineView, ...]
    created_at: datetime
    paid_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None

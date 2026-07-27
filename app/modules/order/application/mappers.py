"""实体 → DTO 的转换。

放在应用层而不是领域层：领域实体不该知道 DTO 的存在。写命令和查询两边都要用，所以单拎出来。
"""

from __future__ import annotations

from app.modules.order.application.dto import OrderLineView, OrderView
from app.modules.order.domain.entities import Order


def to_view(order: Order) -> OrderView:
    return OrderView(
        serial=order.serial,
        customer_id=order.customer_id,
        status=order.status.value,
        total=order.total.amount,
        currency=order.total.currency,
        lines=tuple(
            OrderLineView(
                sku=line.sku,
                name=line.name,
                unit_price=line.unit_price.amount,
                quantity=line.quantity,
                subtotal=line.subtotal.amount,
            )
            for line in order.lines
        ),
        created_at=order.created_at,
        paid_at=order.paid_at,
        cancelled_at=order.cancelled_at,
        cancel_reason=order.cancel_reason,
    )

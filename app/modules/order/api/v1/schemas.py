"""订单 v1 的对外契约。

**改这个文件就是在改 API 兼容性**：加可选字段可以，改字段名/类型/语义要开 v2。
和应用层 DTO 字段重复是刻意的——DTO 想改随时能改，这里改一次全世界的客户端都要跟着动。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_serializer

from app.modules.order.application.dto import OrderLineInput, OrderView, PlaceOrderInput


class OrderLineRequest(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    #: 金额**请用字符串传**（"12.50"）。JSON 的 number 是双精度浮点，12.10 传过来可能变成
    #: 12.099999999999999，pydantic 只能照单全收。字符串是唯一不丢精度的写法。
    unit_price: Decimal = Field(gt=0, examples=["12.50"])
    quantity: int = Field(gt=0, le=9999)


class CreateOrderRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    lines: list[OrderLineRequest] = Field(min_length=1, max_length=100)

    def to_input(self) -> PlaceOrderInput:
        """Schema → DTO 的转换写在接口层，这是 CLAUDE.md 2.4 说的"转换写在边界上"。"""
        return PlaceOrderInput(
            customer_id=self.customer_id,
            lines=tuple(
                OrderLineInput(
                    sku=line.sku,
                    name=line.name,
                    unit_price=line.unit_price,
                    quantity=line.quantity,
                )
                for line in self.lines
            ),
        )


class CancelOrderRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


class OrderLineResponse(BaseModel):
    sku: str
    name: str
    unit_price: Decimal
    quantity: int
    subtotal: Decimal

    @field_serializer("unit_price", "subtotal")
    def _money_to_str(self, value: Decimal) -> str:
        return str(value)


class OrderResponse(BaseModel):
    serial: str
    customer_id: str
    status: str
    total: Decimal
    currency: str
    lines: list[OrderLineResponse]
    created_at: datetime
    paid_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None

    # 金额一律**以字符串返回**：JSON number 是双精度浮点，`25.00` 会变成 `25.0`，金额差一分
    # 的对账问题基本都是这么来的。前端拿字符串可以直接展示、也可以交给 decimal 库算。
    @field_serializer("total")
    def _money_to_str(self, value: Decimal) -> str:
        return str(value)

    @classmethod
    def from_view(cls, view: OrderView) -> OrderResponse:
        return cls(
            serial=view.serial,
            customer_id=view.customer_id,
            status=view.status,
            total=view.total,
            currency=view.currency,
            lines=[
                OrderLineResponse(
                    sku=line.sku,
                    name=line.name,
                    unit_price=line.unit_price,
                    quantity=line.quantity,
                    subtotal=line.subtotal,
                )
                for line in view.lines
            ],
            created_at=view.created_at,
            paid_at=view.paid_at,
            cancelled_at=view.cancelled_at,
            cancel_reason=view.cancel_reason,
        )

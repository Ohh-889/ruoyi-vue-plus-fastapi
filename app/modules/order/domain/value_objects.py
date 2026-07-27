"""订单上下文的值对象。

值对象**不可变、按值相等、没有标识**——两个 100 元就是同一个 100 元，不需要区分是哪一个。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.modules.order.domain.exceptions import InvalidOrder

#: 金额一律保留两位。业务上还没有需要更高精度的场景，先收窄，真需要时再放开比反过来容易。
_EXPONENT = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class Money:
    """金额 + 币种。

    **拒绝 float 入参**：`0.1 + 0.2 != 0.3` 这种事发生在钱上就是对账差一分，而且往往上线
    几个月后才被发现。这里宁可让调用方在开发期就报错，也不做隐式转换。
    """

    amount: Decimal
    currency: str = "CNY"

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Decimal):
            raise InvalidOrder(f"金额必须是 Decimal，收到 {type(self.amount).__name__}")
        if self.amount < 0:
            raise InvalidOrder("金额不能为负")
        # frozen 下改字段只能走 object.__setattr__；量化放构造里做，保证任何一个 Money
        # 实例都已经是两位小数，后面所有比较和相加都不用再操心精度
        object.__setattr__(self, "amount", self.amount.quantize(_EXPONENT, ROUND_HALF_UP))

    @classmethod
    def of(cls, amount: str | int | Decimal, currency: str = "CNY") -> Money:
        """从字符串/整数构造。**不要传 float**，理由见类文档。"""
        return cls(Decimal(amount), currency)

    @classmethod
    def zero(cls, currency: str = "CNY") -> Money:
        return cls(Decimal(0), currency)

    def __add__(self, other: Money) -> Money:
        self._assert_same_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def times(self, quantity: int) -> Money:
        return Money(self.amount * quantity, self.currency)

    def _assert_same_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            # 静默按 1:1 相加会算出一个谁都看不懂的数，不如直接拦住
            raise InvalidOrder(f"币种不一致：{self.currency} 与 {other.currency}")

    def __str__(self) -> str:
        return f"{self.amount} {self.currency}"

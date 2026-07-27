"""订单聚合。

这是整个模块唯一守业务不变量的地方：能不能支付、能不能取消、总价怎么算，都只在这里说了算。
应用层只负责取出聚合、调一个方法、存回去；接口层更是一句业务判断都不写。

**为什么订单值得这样建模，而字典表不值得**（对照 CLAUDE.md 2.3）：订单有状态机、有"已支付
不能取消"这类规则、有跨字段的计算。规则散到 service 或接口里，第二个入口（后台管理、定时
关单、对账补偿）就会漏掉一条，而漏掉的那条一定是最贵的那条。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from app.modules.order.domain.exceptions import InvalidOrder, OrderStateConflict
from app.modules.order.domain.value_objects import Money


class OrderStatus(StrEnum):
    PENDING = "pending"
    PAID = "paid"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class OrderLine:
    """订单行。下单那一刻的价格必须**快照**在这里，不能只存 sku 事后去查商品表——
    商品调价之后，历史订单的金额不能跟着变。"""

    sku: str
    name: str
    unit_price: Money
    quantity: int

    def __post_init__(self) -> None:
        if not self.sku:
            raise InvalidOrder("订单行缺少 sku")
        if self.quantity <= 0:
            raise InvalidOrder(f"{self.sku} 的数量必须大于 0，收到 {self.quantity}")

    @property
    def subtotal(self) -> Money:
        return self.unit_price.times(self.quantity)


@dataclass(slots=True)
class Order:
    """订单聚合根。外部只能通过 `place` 创建，通过 `pay` / `cancel` 改状态。"""

    serial: str
    customer_id: str
    lines: tuple[OrderLine, ...]
    created_at: datetime
    status: OrderStatus = OrderStatus.PENDING
    paid_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancel_reason: str | None = None
    #: 只在本次进程内累积，仓储存完之后由应用层取走发布，不进存储
    events: list[str] = field(default_factory=list, compare=False)

    @classmethod
    def place(
        cls,
        *,
        serial: str,
        customer_id: str,
        lines: tuple[OrderLine, ...],
        now: datetime,
    ) -> Order:
        """下单。不变量在这里一次性守住，构造出来的订单一定是合法的。"""
        if not customer_id:
            raise InvalidOrder("下单人不能为空")
        if not lines:
            raise InvalidOrder("订单至少要有一行")

        skus = [line.sku for line in lines]
        if len(set(skus)) != len(skus):
            # 同一 sku 拆成两行，退款和对账时会算不清哪一行退了，下单时就合并掉更省事
            raise InvalidOrder("同一个 sku 不能出现在多行，请合并数量")

        order = cls(serial=serial, customer_id=customer_id, lines=lines, created_at=now)
        order.events.append("order.placed")
        return order

    @property
    def total(self) -> Money:
        """按行小计求和。**不存字段而是每次算**——存下来就有和明细对不上的可能，
        而订单行是不可变的，重算的成本可以忽略。"""
        total = Money.zero(self.lines[0].unit_price.currency)
        for line in self.lines:
            total = total + line.subtotal  # 币种不一致会在 Money 里抛出来
        return total

    def pay(self, *, now: datetime) -> None:
        """支付。只有待支付的订单能付，重复支付要拦住而不是幂等放行——
        真出现第二次支付请求，说明上游有 bug 或有人重放，放行会造成重复扣款。"""
        if self.status is not OrderStatus.PENDING:
            raise OrderStateConflict(f"订单 {self.serial} 当前是 {self.status}，不能支付")
        self.status = OrderStatus.PAID
        self.paid_at = now
        self.events.append("order.paid")

    def cancel(self, reason: str, *, now: datetime) -> None:
        """取消。**已支付的订单不能在这里取消**——那是退款流程，涉及资金流向，
        必须走单独的用例，不能和"用户点了取消"共用一条路径。"""
        if self.status is OrderStatus.PAID:
            raise OrderStateConflict(f"订单 {self.serial} 已支付，请走退款流程")
        if self.status is OrderStatus.CANCELLED:
            raise OrderStateConflict(f"订单 {self.serial} 已经取消过了")
        if not reason:
            raise InvalidOrder("取消订单必须填原因")
        self.status = OrderStatus.CANCELLED
        self.cancelled_at = now
        self.cancel_reason = reason
        self.events.append("order.cancelled")

    def pull_events(self) -> tuple[str, ...]:
        """取走并清空事件。放这里是为了让"谁发布"这件事显式化：
        聚合只负责记下发生了什么，发布是应用层在事务提交后才做的事。"""
        events = tuple(self.events)
        self.events.clear()
        return events

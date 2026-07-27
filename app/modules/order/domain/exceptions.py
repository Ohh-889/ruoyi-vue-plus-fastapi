"""订单领域异常。

**这里不出现任何 HTTP 语义**——领域层不知道 404 是什么。异常到状态码的映射登记在
`app/modules/order/api/errors.py`，由组装根在启动时注册进 `core.exceptions` 的映射表。
"""

from __future__ import annotations


class OrderError(Exception):
    """订单上下文的业务异常基类。

    单独设基类是为了让接口层能一眼分辨"业务上说不行"和"程序出错了"：前者是预期内的结果，
    记日志不需要堆栈；后者才要报警。
    """


class InvalidOrder(OrderError):
    """构造订单/金额时不变量不满足。"""


class OrderNotFound(OrderError):
    """单号查不到对应的订单。"""

    def __init__(self, serial: str) -> None:
        super().__init__(f"订单不存在：{serial}")
        self.serial = serial


class OrderStateConflict(OrderError):
    """当前状态不允许这个操作，比如已支付的订单再次支付。"""

"""订单领域异常 → HTTP 的映射。

**为什么在这里而不是 `domain/exceptions.py`**：领域层不该知道 404 是什么（CLAUDE.md 3.3）。
**为什么不在 `core/exceptions.py`**：那样 core 就要 import 业务模块，依赖方向反了。

所以由模块的接口层声明这张表，组装根（`app/main.py`）在启动时注册。文案是**固定的通用
句子**，不带异常里的单号——同一套规则对技术异常和业务异常一致，避免哪天有人往异常消息里
塞了内部信息就顺着响应漏出去。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping
from app.modules.order.domain.exceptions import (
    InvalidOrder,
    OrderNotFound,
    OrderStateConflict,
)

ORDER_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    OrderNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "订单不存在"),
    # CONFLICT 而不是 BAD_REQUEST：请求本身是合法的，是资源当前状态不允许——客户端改状态后可以重试
    OrderStateConflict: ErrorMapping(HTTPStatus.CONFLICT, "订单当前状态不允许该操作"),
    InvalidOrder: ErrorMapping(HTTPStatus.BAD_REQUEST, "订单数据不合法"),
}

"""异常 → HTTP 语义的映射表。

**为什么放在 core 而不是 api 层**：操作日志（`app/core/operlog`）也要用这张表来记录接口
真实返回的状态码。如果映射只存在于 api 的异常处理器里，operlog 就只能把所有非
HTTPException 一律记成 500，审计日志里的状态码会和客户端实际收到的对不上——审计日志对不上
真实响应，比没有审计日志更误导人。依赖方向也只允许这样：core 不能 import api。

这里只产出「状态码 + 对外文案」，不构造 Response——那是 api 层的事，core 不碰框架的响应对象。

**对外文案一律是固定的通用句子，不带原始异常信息。** redis 的报错会带上内网地址和端口
（实测：`Error ... connecting to localhost:6399.`），泄漏给客户端等于免费提供内网拓扑。
完整异常留给日志。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import LockError, RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

DEFAULT_STATUS_CODE = HTTPStatus.INTERNAL_SERVER_ERROR


@dataclass(frozen=True, slots=True)
class ErrorMapping:
    """一类异常对外表现成什么样。"""

    #: 传 `http.HTTPStatus` 常量而不是字面量（`HTTPStatus.CONFLICT` 比 `409` 一眼看得懂它
    #: 在说什么）。它是 int 的子类，`str()` 出来仍然是 `"409"`，所以 `business_code` 和
    #: `JSONResponse(status_code=...)` 都照常工作——**这条依赖 Python 3.11+**，更老的版本
    #: `str(HTTPStatus.CONFLICT)` 会得到 `"HTTPStatus.CONFLICT"` 并被原样写进响应体。
    status_code: int
    #: 返回给客户端的文案，必须是与具体异常无关的通用句子
    message: str
    #: 503 时告诉客户端多久后可以重试（秒），None 表示不下发 Retry-After
    retry_after: int | None = None
    #: 响应信封里的业务码。None 表示直接用 HTTP 状态码的字符串形式，绝大多数情况都够用。
    #: 只有**前端要按码走特殊流程**时才需要显式指定——令牌过期要触发自动续签、强制登出要
    #: 弹框，这些都不是 HTTP 状态码能表达的（一个 401 分不出"续签一下就能过"和"必须重新
    #: 登录"）。前端 skyroc-admin 的 VITE_SERVICE_EXPIRED_TOKEN_CODES / LOGOUT_CODES
    #: 就是按这个用的。
    code: str | None = None

    @property
    def business_code(self) -> str:
        """最终写进响应体 `code` 字段的值。"""
        return self.code if self.code is not None else str(self.status_code)


ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 抢锁失败说明同一资源正在被别的请求处理，是可重试的瞬时状态，不是服务端故障
    LockError: ErrorMapping(
        HTTPStatus.SERVICE_UNAVAILABLE, "业务处理中，请稍后再试", retry_after=1
    ),
    # AuthenticationError / BusyLoadingError 都是 ConnectionError 的子类，一并落到这里
    RedisConnectionError: ErrorMapping(
        HTTPStatus.SERVICE_UNAVAILABLE, "服务暂时不可用，请稍后再试", retry_after=5
    ),
    RedisTimeoutError: ErrorMapping(
        HTTPStatus.SERVICE_UNAVAILABLE, "服务暂时不可用，请稍后再试", retry_after=5
    ),
    # 兜底：ResponseError / DataError 这类多半是代码写错了（类型不匹配、参数非法），
    # 重试也没用，所以是 500 而不是 503
    RedisError: ErrorMapping(HTTPStatus.INTERNAL_SERVER_ERROR, "服务内部错误"),
}


def register_error_mappings(mappings: Mapping[type[Exception], ErrorMapping]) -> None:
    """业务模块把自己的领域异常登记进来，由组装根（`app/main.py`）在启动时调用。

    **为什么要有这个函数**：领域异常不能自带 HTTP 状态码（领域层不知道 404 是什么），
    而 core 又不能反过来 import `app.modules`。所以表的结构留在 core，内容由外层填。

    重复登记同一个异常类会**直接抛错**，不静默覆盖：两个模块给同一个异常配了不同状态码，
    生效的那个取决于 import 顺序——这种 bug 查起来能耗掉一天。
    """
    for exc_type, mapping in mappings.items():
        existing = ERROR_MAPPINGS.get(exc_type)
        if existing is not None and existing != mapping:
            raise ValueError(f"{exc_type.__name__} 已经登记过不同的映射：{existing} vs {mapping}")
    ERROR_MAPPINGS.update(mappings)


def resolve_error_mapping(exc: Exception) -> ErrorMapping | None:
    """按 MRO 找最具体的映射，没登记过返回 None。

    刻意用 MRO 查找而不是按顺序 isinstance：starlette 挑异常处理器用的就是 MRO
    （`_lookup_exception_handler`），两边算法一致才能保证 operlog 记的状态码和客户端
    收到的一定相同。换成 isinstance 遍历，表的顺序一改两边就会悄悄分叉。
    """
    for cls in type(exc).__mro__:
        mapping = ERROR_MAPPINGS.get(cls)
        if mapping is not None:
            return mapping
    return None


def status_code_for(exc: Exception) -> int:
    """异常最终对应的 HTTP 状态码，未登记的按 500 算。"""
    mapping = resolve_error_mapping(exc)
    return mapping.status_code if mapping is not None else DEFAULT_STATUS_CODE

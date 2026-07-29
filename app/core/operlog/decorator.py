"""@oper_log 装饰器：给接口挂上操作日志声明。"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any, TypeVar

from app.core.operlog.types import BusinessType, LogMeta, OperatorType

LOG_META_ATTR = "__oper_log__"

F = TypeVar("F", bound=Callable[..., Any])


def oper_log(
    title: str,
    *,
    business_type: BusinessType = BusinessType.OTHER,
    operator_type: OperatorType = OperatorType.MANAGE,
    save_request: bool = True,
    save_response: bool = True,
    exclude_params: Iterable[str] = (),
) -> Callable[[F], F]:
    """声明这个接口要记操作日志。

    只在函数对象上贴一个属性，不做任何包装。FastAPI 靠 inspect.signature 解析参数来
    做校验和生成 OpenAPI，包一层很容易把 Annotated / Depends 的类型信息弄丢。真正的拦截
    在 OperLogRoute 里做。

    >>> @oper_log("用户管理", business_type=BusinessType.INSERT, exclude_params=["password"])
    ... async def create_user(...): ...
    """
    meta = LogMeta(
        title=title,
        business_type=business_type,
        operator_type=operator_type,
        save_request=save_request,
        save_response=save_response,
        exclude_params=frozenset(name.lower() for name in exclude_params),
    )

    def decorate(func: F) -> F:
        setattr(func, LOG_META_ATTR, meta)
        return func

    return decorate


def get_log_meta(endpoint: Callable[..., Any]) -> LogMeta | None:
    """取出 endpoint 上的声明，没标注返回 None。"""
    return getattr(endpoint, LOG_META_ATTR, None)

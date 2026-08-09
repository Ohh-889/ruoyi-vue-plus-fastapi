"""当前租户上下文。

放 ContextVar：它跟着异步任务一起传播，不会像模块级全局变量那样把 A 请求的租户串到 B 请求
上。设置它的是请求入口（`modules/auth/dependencies.py` 解析令牌那一步）。

在 core 而不是跟着 `TenantScoped` 那一列放 infra/db：数据库和 redis 两个设施都要读它，放在
其中一边会让另一边横向 import 过去。这里只有一个 ContextVar，不碰任何 IO。

设过之后，ORM 查询的租户条件由 `infra/db/scoping.py` 自动补，redis key 的租户段由
`infra/redis/client.py` 自动加。上下文是空的时候两边都不加，所以登录、注册这些发生在拿到
身份之前的操作仍然要把租户当参数自己传。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

# 默认租户，和 RuoYi 的 TenantConstants.DEFAULT_TENANT_ID 一致。没开多租户时所有数据都落在
# 这个租户下。
DEFAULT_TENANT_ID = "000000"

_current_tenant_id: ContextVar[str | None] = ContextVar("current_tenant_id", default=None)


class MissingTenantContext(RuntimeError):
    """需要租户上下文但没有。装配漏了，所以不登记进错误映射表，照常上抛成 500。"""


def get_current_tenant_id() -> str | None:
    """当前调用链属于哪个租户，没设过返回 None。"""
    return _current_tenant_id.get()


def require_current_tenant_id() -> str:
    """取当前租户，没有就抛。写入路径用这个。

    拿到 None 还往下走会落一行 tenant_id 为空的数据，它从此不属于任何租户，按租户查的语句谁
    都看不见它，删也删不掉。
    """
    tenant_id = _current_tenant_id.get()
    if tenant_id is None:
        raise MissingTenantContext("当前调用链上没有设置租户")
    return tenant_id


def set_current_tenant_id(tenant_id: str | None) -> None:
    """请求入口用。

    不用复位：每个请求跑在自己的 task 上，上下文跟着 task 一起销毁，不会串到下一个请求。
    脱离请求的场景用下面的 tenant_scope。
    """
    _current_tenant_id.set(tenant_id)


@contextmanager
def tenant_scope(tenant_id: str) -> Iterator[None]:
    """在当前调用链上启用某个租户，离开时恢复成进来时的值。

    用 token 复位，不是设回 None。嵌套时退出内层要回到外层那个租户，置 None 会把外层一起清掉。
    """
    token = _current_tenant_id.set(tenant_id)
    try:
        yield
    finally:
        _current_tenant_id.reset(token)

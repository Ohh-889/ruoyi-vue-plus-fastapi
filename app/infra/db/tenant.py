"""租户上下文和租户列。

当前租户放 ContextVar：它跟着异步任务一起传播，不会像模块级全局变量那样把 A 请求的租户串到
B 请求上。

隔离条件和软删除一样要查询自己写：where(X.tenant_id == require_current_tenant_id())。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

# 默认租户，和 RuoYi 的 TenantConstants.DEFAULT_TENANT_ID 一致。没开多租户时所有数据都落在
# 这个租户下。
DEFAULT_TENANT_ID = "000000"

_current_tenant_id: ContextVar[str | None] = ContextVar("current_tenant_id", default=None)


class MissingTenantContext(RuntimeError):
    """需要租户上下文但没有。装配漏了，所以不登记进错误映射表，照常上抛成 500。"""


class TenantScoped:
    """需要按租户隔离的表继承它。

    列上没有指向 sys_tenant.tenant_id 的外键。跨模块的约束会把两个模块的 schema 焊死，将来
    拆服务时得先拆约束；RuoYi 全项目也没建过外键。完整性由用例保证。

    也不建单列索引，实际查询几乎总是"租户 + 别的条件"，最左前缀本来就覆盖了单列查询。代价是
    每张表都要自己保证 tenant_id 是某个索引的最左列，漏了就是全表扫描，测试里有一条守着。
    """

    # varchar 而不是整型外键，跟 RuoYi 的 sys_user.tenant_id 一致，存量数据导过来不用转换。
    tenant_id: Mapped[str] = mapped_column(
        String(20), server_default=DEFAULT_TENANT_ID, comment="租户编号"
    )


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

"""租户列。

当前租户是谁在 `app/core/tenant.py`，redis 那边也要读它。这里只有 ORM 的那一列，以及写入
时踩到租户边界的异常。
"""

from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.tenant import DEFAULT_TENANT_ID


class CrossTenantWrite(RuntimeError):
    """想把数据写进别的租户，或者想改一行数据的归属。

    不登记进错误映射表：能走到这里说明用例把租户搞混了，是代码 bug 不是用户输入问题，
    500 加一条堆栈正是要的。
    """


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

"""ORM 通用列：审计字段和软删除标记。

审计字段已经并进 AuditedBase / TenantBase，直接继承那两个就有了。软删除是正交的，要就自己加：

    class User(SoftDeleteMixin, TenantBase):
        ...

时间戳取的是数据库服务端时区。部署时把 MySQL 的 time_zone 设成 '+00:00'，否则换了时区的
从库上读出来会差几个小时，而且不会有任何地方报错。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

# 用 CURRENT_TIMESTAMP 而不是 func.now()。func.now() 在 MySQL 上渲染成 now()，而 MySQL 把
# 默认值读回来报的是 CURRENT_TIMESTAMP，两边对不上，autogenerate 每次都会多生成一条改默认值
# 的空迁移。
_NOW = text("CURRENT_TIMESTAMP")


class DelFlag(StrEnum):
    """删除标志的取值，和 RuoYi 的 logicNotDeleteValue / logicDeleteValue 一致。

    值写错不会报错，那些行会被当成未删除全部查出来。
    """

    EXISTS = "0"
    DELETED = "1"


class SoftDeleteMixin:
    """删除标志。

    没有全局过滤器，查询要自己带上 where(X.del_flag == DelFlag.EXISTS)。租户条件是自动补的
    （scoping.py），软删除不跟着走：自动过滤只能作用于 select，作用于 update 会让"把 del_flag
    置成 1"这次软删除自己把自己过滤掉，而这种一半自动比全手写更容易误判。收敛到各模块的
    repository，那里还留得住导出、对账这些要看已删除数据的口子。
    """

    # 不建单列索引，只有两个值优化器不会走。要索引就在 __table_args__ 里建成复合的。
    del_flag: Mapped[str] = mapped_column(
        String(1),
        default=DelFlag.EXISTS,
        server_default=DelFlag.EXISTS.value,
        comment="删除标志（0代表存在 1代表删除）",
    )

    def mark_deleted(self) -> None:
        """标记删除。不物理删，历史数据要能追溯。"""
        self.del_flag = DelFlag.DELETED


class AuditMixin:
    """谁在什么时候建的、改的。

    create_dept / create_by / update_by 由 `scoping.py` 的 before_flush 自动填，取的是当前
    操作者上下文。拿不到操作者时留空，脚本和定时任务写进来的数据就是没有操作人。

    两个时间戳不走那条路，交给数据库的 CURRENT_TIMESTAMP：应用侧算好再写的话，多个节点的
    时钟差会直接落进这两列。

    **INSERT 之后要读这两列的用例，必须先 `await session.refresh(实体)`。** MySQL 不支持
    `INSERT ... RETURNING`，写完这两列在实例上还是空的，直接读会触发惰性加载，异步下抛
    MissingGreenlet——而那时行已经提交，客户端拿到 500，数据却写进去了。sqlite 支持
    RETURNING，所以测试里看不见，各模块的测试要按 menu 那样把 `insert_returning` 关掉。
    """

    create_dept: Mapped[int | None] = mapped_column(BigInteger, comment="创建部门")
    create_by: Mapped[int | None] = mapped_column(BigInteger, comment="创建者")
    update_by: Mapped[int | None] = mapped_column(BigInteger, comment="更新者")
    created_at: Mapped[datetime] = mapped_column(server_default=_NOW, comment="创建时间")
    # onupdate 由 SQLAlchemy 拼进 UPDATE 语句，绕开 ORM 直接执行 SQL 不会刷新它。
    updated_at: Mapped[datetime] = mapped_column(
        server_default=_NOW, onupdate=func.now(), comment="更新时间"
    )

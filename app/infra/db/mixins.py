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

    没有全局过滤器，查询要自己带上 where(X.del_flag == DelFlag.EXISTS)。自动追加条件在
    join、子查询和关系加载里行为不一致，出问题时的表现是某几行莫名其妙查不到。要收敛就收敛
    到各模块的 repository，那里还留得住导出、对账这些要看已删除数据的口子。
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

    create_dept / create_by / update_by 只建列不自动填，还没有"当前登录用户"这个上下文。
    等接了登录再补 before_flush 监听器，那时列已经在库里，不用改表。
    """

    create_dept: Mapped[int | None] = mapped_column(BigInteger, comment="创建部门")
    create_by: Mapped[int | None] = mapped_column(BigInteger, comment="创建者")
    update_by: Mapped[int | None] = mapped_column(BigInteger, comment="更新者")
    created_at: Mapped[datetime] = mapped_column(server_default=_NOW, comment="创建时间")
    # onupdate 由 SQLAlchemy 拼进 UPDATE 语句，绕开 ORM 直接执行 SQL 不会刷新它。
    updated_at: Mapped[datetime] = mapped_column(
        server_default=_NOW, onupdate=func.now(), comment="更新时间"
    )

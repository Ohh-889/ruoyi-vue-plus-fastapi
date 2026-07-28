"""部门表。

树结构存两份：parent_id 指向父部门，ancestors 是从根到父的 id 列表（`0,100,101`）。两份必须
一致，所以只能通过 attach_to() 改，别分别赋值。

冗余存 ancestors 是为了一条 SQL 查出整棵子树。数据权限过滤每个请求都要跑，只有 parent_id
的话得递归展开。

根部门的 parent_id 是 0 不是 NULL，ancestors 是 `"0"`，跟 RuoYi 一致。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Index, Integer, String, or_, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.elements import ColumnElement

from app.infra.db import TenantBase
from app.infra.db.mixins import SoftDeleteMixin
from app.modules.dept.constants import (
    ANCESTOR_SEPARATOR,
    DEPT_NAME_MAX_LENGTH,
    ROOT_DEPT_ID,
)
from app.modules.dept.exceptions import DeptCycle
from app.shared.enums import Status

# 空串默认值要写成 text("''")。直接给 Python 的 ""，autogenerate 每次都会拿它和数据库报回来
# 的 '' 比，判定不一致，生成一条改默认值的空迁移。
_EMPTY = text("''")


class Dept(SoftDeleteMixin, TenantBase):
    __tablename__ = "sys_dept"
    __table_args__ = (
        # 查直接下级用 (tenant_id, parent_id)，最左前缀顺带覆盖"只按租户查"。ancestors 没建
        # 索引，部门表通常只有几百行，长到需要索引再说。
        Index("ix_sys_dept_tenant_id_parent_id", "tenant_id", "parent_id"),
        {"comment": "部门表"},
    )

    id: Mapped[int] = mapped_column(
        "dept_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="部门id",
    )
    parent_id: Mapped[int] = mapped_column(
        BigInteger, default=ROOT_DEPT_ID, server_default=str(ROOT_DEPT_ID), comment="父部门id"
    )
    ancestors: Mapped[str] = mapped_column(
        String(500), default="", server_default=_EMPTY, comment="祖级列表"
    )
    dept_name: Mapped[str] = mapped_column(
        String(DEPT_NAME_MAX_LENGTH), default="", server_default=_EMPTY, comment="部门名称"
    )
    dept_category: Mapped[str | None] = mapped_column(String(100), comment="部门类别编码")
    order_num: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="显示顺序"
    )
    # 指向 sys_user.user_id，不建外键，那是另一个上下文的表。
    leader: Mapped[int | None] = mapped_column(BigInteger, comment="负责人")
    phone: Mapped[str | None] = mapped_column(String(11), comment="联系电话")
    email: Mapped[str | None] = mapped_column(String(50), comment="邮箱")
    status: Mapped[str] = mapped_column(
        String(1),
        default=Status.NORMAL,
        server_default=Status.NORMAL.value,
        comment="部门状态（0正常 1停用）",
    )

    @property
    def is_root(self) -> bool:
        return self.parent_id == ROOT_DEPT_ID

    @property
    def ancestor_ids(self) -> list[int]:
        """从根到父部门的 id，第一个固定是 ROOT_DEPT_ID。"""
        return [int(part) for part in self.ancestors.split(ANCESTOR_SEPARATOR) if part]

    @property
    def path(self) -> str:
        """本部门的直接下级应该有的 ancestors 值。"""
        return f"{self.ancestors}{ANCESTOR_SEPARATOR}{self.id}"

    def attach_to(self, parent: Dept | None) -> None:
        """挂到 parent 下面，传 None 表示挂到根。

        parent_id 和 ancestors 只能一起改。改一个漏一个的话，按 ancestors 查子树的地方和按
        parent_id 查直接下级的地方会给出两套互相矛盾的结果，两边都不报错。

        只改自己这一行，子孙的 ancestors 要调用方跟着重算。
        """
        if parent is None:
            self.parent_id = ROOT_DEPT_ID
            self.ancestors = str(ROOT_DEPT_ID)
            return
        if parent.id == self.id or self.id in parent.ancestor_ids:
            raise DeptCycle(self.id)
        self.parent_id = parent.id
        self.ancestors = parent.path

    def descendants_filter(self) -> ColumnElement[bool]:
        """匹配本部门所有子孙（不含自己）的查询条件。

        不能简写成 `LIKE '0,100%'`：ancestors 是 `'0,1000'` 的行也会中，1000 号部门的下级
        会被算进 100 号里。分隔符必须参与匹配。

        RuoYi 用 find_in_set，结果一样但用不上索引，而且 sqlite 没这个函数，测试跑不了。
        """
        return or_(
            Dept.ancestors == self.path,
            Dept.ancestors.startswith(f"{self.path}{ANCESTOR_SEPARATOR}", autoescape=True),
        )

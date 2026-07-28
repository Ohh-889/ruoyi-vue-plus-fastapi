"""岗位信息表。

岗位属于租户和部门，但不使用逻辑删除。岗位编码、岗位名称的查重属于岗位管理用例，不在 ORM
模型中增加 RuoYi 原表没有的唯一约束。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import TenantBase
from app.shared.enums import Status


class Post(TenantBase):
    __tablename__ = "sys_post"
    __table_args__ = (
        Index("ix_sys_post_tenant_id_dept_id", "tenant_id", "dept_id"),
        {"comment": "岗位信息表"},
    )

    id: Mapped[int] = mapped_column(
        "post_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="岗位ID",
    )
    # 指向 sys_dept.dept_id，不建跨模块外键。
    dept_id: Mapped[int] = mapped_column(BigInteger, comment="部门id")
    post_code: Mapped[str] = mapped_column(String(64), comment="岗位编码")
    post_category: Mapped[str | None] = mapped_column(String(100), comment="岗位类别编码")
    post_name: Mapped[str] = mapped_column(String(50), comment="岗位名称")
    post_sort: Mapped[int] = mapped_column(Integer, comment="显示顺序")
    status: Mapped[str] = mapped_column(
        String(1),
        default=Status.NORMAL,
        server_default=Status.NORMAL.value,
        comment="状态（0正常 1停用）",
    )
    remark: Mapped[str | None] = mapped_column(String(500), comment="备注")

"""角色信息表。

角色属于租户，并使用逻辑删除。角色与菜单、部门的关联由各自的关联表维护，不在角色模型里
存放临时 id 列表。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Boolean, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import Base, TenantBase
from app.infra.db.mixins import SoftDeleteMixin
from app.modules.role.constants import DataScope
from app.shared.enums import Status


class Role(SoftDeleteMixin, TenantBase):
    __tablename__ = "sys_role"
    __table_args__ = (
        Index("ix_sys_role_tenant_id_del_flag", "tenant_id", "del_flag"),
        {"comment": "角色信息表"},
    )

    id: Mapped[int] = mapped_column(
        "role_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="角色ID",
    )
    role_name: Mapped[str] = mapped_column(String(30), comment="角色名称")
    role_key: Mapped[str] = mapped_column(String(100), comment="角色权限字符串")
    role_sort: Mapped[int] = mapped_column(Integer, comment="显示顺序")
    data_scope: Mapped[str] = mapped_column(
        String(1),
        default=DataScope.ALL,
        server_default=DataScope.ALL.value,
        comment=("数据范围（1全部 2自定 3本部门 4本部门及以下 5仅本人 6部门及以下或本人）"),
    )
    menu_check_strictly: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="1", comment="菜单树选择项是否关联显示"
    )
    dept_check_strictly: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="1", comment="部门树选择项是否关联显示"
    )
    status: Mapped[str] = mapped_column(
        String(1),
        default=Status.NORMAL,
        server_default=Status.NORMAL.value,
        comment="角色状态（0正常 1停用）",
    )
    remark: Mapped[str | None] = mapped_column(String(500), comment="备注")


class RoleDept(Base):
    """角色和自定义数据权限部门的关联。"""

    __tablename__ = "sys_role_dept"
    __table_args__ = ({"comment": "角色和部门关联表"},)

    role_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="角色ID")
    dept_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="部门ID")


class RoleMenu(Base):
    """角色和菜单权限的关联。"""

    __tablename__ = "sys_role_menu"
    __table_args__ = ({"comment": "角色和菜单关联表"},)

    role_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="角色ID")
    menu_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="菜单ID")

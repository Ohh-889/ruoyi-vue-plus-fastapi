"""create sys menu

Revision ID: 35760c086d6a
Revises: d6fb28e1369c
Create Date: 2026-07-29

创建菜单权限表，作为后续菜单初始化数据的结构前置。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "35760c086d6a"
down_revision: str | Sequence[str] | None = "d6fb28e1369c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_menu",
        sa.Column(
            "menu_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="菜单ID",
        ),
        sa.Column("menu_name", sa.String(length=50), nullable=False, comment="菜单名称"),
        sa.Column(
            "parent_id", sa.BigInteger(), server_default="0", nullable=False, comment="父菜单ID"
        ),
        sa.Column(
            "order_num", sa.Integer(), server_default="0", nullable=False, comment="显示顺序"
        ),
        sa.Column(
            "path",
            sa.String(length=200),
            server_default=sa.text("''"),
            nullable=False,
            comment="路由地址",
        ),
        sa.Column("component", sa.String(length=255), nullable=True, comment="组件路径"),
        sa.Column("query_param", sa.String(length=255), nullable=True, comment="路由参数"),
        sa.Column(
            "is_frame", sa.Integer(), server_default="1", nullable=False, comment="是否为外链（0是 1否）"
        ),
        sa.Column(
            "is_cache", sa.Integer(), server_default="0", nullable=False, comment="是否缓存（0缓存 1不缓存）"
        ),
        sa.Column(
            "menu_type",
            sa.String(length=1),
            server_default=sa.text("''"),
            nullable=False,
            comment="菜单类型（M目录 C菜单 F按钮）",
        ),
        sa.Column(
            "visible",
            sa.String(length=1),
            server_default="0",
            nullable=False,
            comment="显示状态（0显示 1隐藏）",
        ),
        sa.Column(
            "status",
            sa.String(length=1),
            server_default="0",
            nullable=False,
            comment="菜单状态（0正常 1停用）",
        ),
        sa.Column("perms", sa.String(length=100), nullable=True, comment="权限标识"),
        sa.Column(
            "icon",
            sa.String(length=100),
            server_default="#",
            nullable=False,
            comment="菜单图标",
        ),
        sa.Column(
            "remark",
            sa.String(length=500),
            server_default=sa.text("''"),
            nullable=False,
            comment="备注",
        ),
        sa.Column("create_dept", sa.BigInteger(), nullable=True, comment="创建部门"),
        sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建者"),
        sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新者"),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="创建时间",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="更新时间",
        ),
        sa.PrimaryKeyConstraint("menu_id", name=op.f("pk_sys_menu")),
        comment="菜单权限表",
    )


def downgrade() -> None:
    op.drop_table("sys_menu")

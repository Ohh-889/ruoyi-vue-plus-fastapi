"""create sys role

Revision ID: f196162dac9d
Revises: 55c723a4ee4b
Create Date: 2026-07-29

创建角色表，作为后续角色初始化数据的结构前置。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f196162dac9d"
down_revision: str | Sequence[str] | None = "55c723a4ee4b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_role",
        sa.Column(
            "role_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="角色ID",
        ),
        sa.Column("role_name", sa.String(length=30), nullable=False, comment="角色名称"),
        sa.Column("role_key", sa.String(length=100), nullable=False, comment="角色权限字符串"),
        sa.Column("role_sort", sa.Integer(), nullable=False, comment="显示顺序"),
        sa.Column(
            "data_scope",
            sa.String(length=1),
            server_default="1",
            nullable=False,
            comment="数据范围（1全部 2自定 3本部门 4本部门及以下 5仅本人 6部门及以下或本人）",
        ),
        sa.Column(
            "menu_check_strictly",
            sa.Boolean(),
            server_default="1",
            nullable=False,
            comment="菜单树选择项是否关联显示",
        ),
        sa.Column(
            "dept_check_strictly",
            sa.Boolean(),
            server_default="1",
            nullable=False,
            comment="部门树选择项是否关联显示",
        ),
        sa.Column(
            "status",
            sa.String(length=1),
            server_default="0",
            nullable=False,
            comment="角色状态（0正常 1停用）",
        ),
        sa.Column("remark", sa.String(length=500), nullable=True, comment="备注"),
        sa.Column(
            "del_flag",
            sa.String(length=1),
            server_default="0",
            nullable=False,
            comment="删除标志（0代表存在 1代表删除）",
        ),
        sa.Column(
            "tenant_id",
            sa.String(length=20),
            server_default="000000",
            nullable=False,
            comment="租户编号",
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
        sa.PrimaryKeyConstraint("role_id", name=op.f("pk_sys_role")),
        comment="角色信息表",
    )
    op.create_index(
        "ix_sys_role_tenant_id_del_flag",
        "sys_role",
        ["tenant_id", "del_flag"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_sys_role_tenant_id_del_flag", table_name="sys_role")
    op.drop_table("sys_role")

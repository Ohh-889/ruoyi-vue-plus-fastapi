"""create sys post

Revision ID: 030bd4f23e85
Revises: ad3892472961
Create Date: 2026-07-29

创建岗位信息表。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "030bd4f23e85"
down_revision: str | Sequence[str] | None = "ad3892472961"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_post",
        sa.Column(
            "post_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="岗位ID",
        ),
        sa.Column("dept_id", sa.BigInteger(), nullable=False, comment="部门id"),
        sa.Column("post_code", sa.String(length=64), nullable=False, comment="岗位编码"),
        sa.Column(
            "post_category",
            sa.String(length=100),
            nullable=True,
            comment="岗位类别编码",
        ),
        sa.Column("post_name", sa.String(length=50), nullable=False, comment="岗位名称"),
        sa.Column("post_sort", sa.Integer(), nullable=False, comment="显示顺序"),
        sa.Column(
            "status",
            sa.String(length=1),
            server_default="0",
            nullable=False,
            comment="状态（0正常 1停用）",
        ),
        sa.Column("remark", sa.String(length=500), nullable=True, comment="备注"),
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
        sa.PrimaryKeyConstraint("post_id", name=op.f("pk_sys_post")),
        comment="岗位信息表",
    )
    op.create_index(
        "ix_sys_post_tenant_id_dept_id",
        "sys_post",
        ["tenant_id", "dept_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_sys_post_tenant_id_dept_id", table_name="sys_post")
    op.drop_table("sys_post")

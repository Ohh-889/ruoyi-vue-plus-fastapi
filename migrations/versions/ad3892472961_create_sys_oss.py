"""create sys oss

Revision ID: ad3892472961
Revises: 648f8536597f
Create Date: 2026-07-29

创建 OSS 对象存储记录表。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ad3892472961"
down_revision: str | Sequence[str] | None = "648f8536597f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_oss",
        sa.Column(
            "oss_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="对象存储主键",
        ),
        sa.Column(
            "file_name",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="文件名",
        ),
        sa.Column(
            "original_name",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="原名",
        ),
        sa.Column(
            "file_suffix",
            sa.String(length=10),
            server_default=sa.text("''"),
            nullable=False,
            comment="文件后缀名",
        ),
        sa.Column("url", sa.String(length=500), nullable=False, comment="URL地址"),
        sa.Column("ext1", sa.Text(), nullable=True, comment="扩展字段"),
        sa.Column(
            "service",
            sa.String(length=20),
            server_default="minio",
            nullable=False,
            comment="服务商",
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
        sa.PrimaryKeyConstraint("oss_id", name=op.f("pk_sys_oss")),
        comment="OSS对象存储表",
    )
    op.create_index(
        "ix_sys_oss_tenant_id_oss_id",
        "sys_oss",
        ["tenant_id", "oss_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_sys_oss_tenant_id_oss_id", table_name="sys_oss")
    op.drop_table("sys_oss")

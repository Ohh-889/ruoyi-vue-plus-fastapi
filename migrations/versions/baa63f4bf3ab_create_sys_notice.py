"""create sys notice

Revision ID: baa63f4bf3ab
Revises: b7e41c9a2f08
Create Date: 2026-08-06

创建通知公告表。

`notice_content` 建成 LONGTEXT，RuoYi 那边是 longblob：内容本来就是文本，用 blob 存会让库里
的公告没法直接查看和检索，容量两者一样。sqlite 上退化成 TEXT，测试不受影响。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import LONGTEXT

# revision identifiers, used by Alembic.
revision: str = "baa63f4bf3ab"
down_revision: str | Sequence[str] | None = "b7e41c9a2f08"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_notice",
        sa.Column(
            "notice_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="公告ID",
        ),
        sa.Column("notice_title", sa.String(length=50), nullable=False, comment="公告标题"),
        sa.Column(
            "notice_type",
            sa.String(length=1),
            nullable=False,
            comment="公告类型（1通知 2公告）",
        ),
        sa.Column(
            "notice_content",
            sa.Text().with_variant(LONGTEXT(), "mysql"),
            nullable=True,
            comment="公告内容",
        ),
        sa.Column(
            "status",
            sa.String(length=1),
            server_default="0",
            nullable=False,
            comment="公告状态（0正常 1关闭）",
        ),
        sa.Column("remark", sa.String(length=255), nullable=True, comment="备注"),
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
        sa.PrimaryKeyConstraint("notice_id", name=op.f("pk_sys_notice")),
        comment="通知公告表",
    )
    op.create_index(
        "ix_sys_notice_tenant_id_notice_id",
        "sys_notice",
        ["tenant_id", "notice_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_sys_notice_tenant_id_notice_id", table_name="sys_notice")
    op.drop_table("sys_notice")

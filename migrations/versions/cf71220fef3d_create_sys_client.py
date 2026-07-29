"""create sys client

Revision ID: cf71220fef3d
Revises: d153d1bab65b
Create Date: 2026-07-29

创建系统授权客户端表。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "cf71220fef3d"
down_revision: str | Sequence[str] | None = "d153d1bab65b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_client",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="id",
        ),
        sa.Column("client_id", sa.String(length=64), nullable=True, comment="客户端id"),
        sa.Column("client_key", sa.String(length=32), nullable=True, comment="客户端key"),
        sa.Column("client_secret", sa.String(length=255), nullable=True, comment="客户端秘钥"),
        sa.Column("grant_type", sa.String(length=255), nullable=True, comment="授权类型"),
        sa.Column("device_type", sa.String(length=32), nullable=True, comment="设备类型"),
        sa.Column(
            "active_timeout",
            sa.Integer(),
            server_default="1800",
            nullable=False,
            comment="token活跃超时时间",
        ),
        sa.Column(
            "timeout",
            sa.Integer(),
            server_default="604800",
            nullable=False,
            comment="token固定超时时间",
        ),
        sa.Column(
            "status",
            sa.String(length=1),
            server_default="0",
            nullable=False,
            comment="状态（0正常 1停用）",
        ),
        sa.Column(
            "del_flag",
            sa.String(length=1),
            server_default="0",
            nullable=False,
            comment="删除标志（0代表存在 1代表删除）",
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sys_client")),
        comment="系统授权表",
    )


def downgrade() -> None:
    op.drop_table("sys_client")

"""create sys config

Revision ID: a1c7d5e93b40
Revises: e07b5c1a8d64
Create Date: 2026-08-07

创建参数配置表。

一处和 RuoYi 的建表不一样：加了 (tenant_id, config_key) 唯一约束。RuoYi 只在 service 里查重，
并发的两个新增都能通过，之后"按键名取值"就成了两行里挑一行，取到哪一行看查询顺序。显式命名
是为了让降级脚本 drop 得到（MySQL 自己编的约束名各环境可能不同）。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c7d5e93b40"
down_revision: str | Sequence[str] | None = "e07b5c1a8d64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_config",
        sa.Column(
            "config_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="参数主键",
        ),
        sa.Column("config_name", sa.String(length=100), nullable=False, comment="参数名称"),
        sa.Column("config_key", sa.String(length=100), nullable=False, comment="参数键名"),
        sa.Column("config_value", sa.String(length=500), nullable=False, comment="参数键值"),
        sa.Column(
            "config_type",
            sa.String(length=1),
            server_default="N",
            nullable=False,
            comment="系统内置（Y是 N否）",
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
        sa.PrimaryKeyConstraint("config_id", name=op.f("pk_sys_config")),
        sa.UniqueConstraint("tenant_id", "config_key", name="uq_sys_config_tenant_id_config_key"),
        comment="参数配置表",
    )


def downgrade() -> None:
    op.drop_table("sys_config")

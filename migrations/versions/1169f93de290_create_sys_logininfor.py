"""create sys logininfor

Revision ID: 1169f93de290
Revises: 54dee4ab8dd7
Create Date: 2026-07-29

创建系统访问记录表。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1169f93de290"
down_revision: str | Sequence[str] | None = "54dee4ab8dd7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_logininfor",
        sa.Column(
            "info_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="访问ID",
        ),
        sa.Column(
            "user_name",
            sa.String(length=50),
            server_default=sa.text("''"),
            nullable=False,
            comment="用户账号",
        ),
        sa.Column(
            "client_key",
            sa.String(length=32),
            server_default=sa.text("''"),
            nullable=False,
            comment="客户端",
        ),
        sa.Column(
            "device_type",
            sa.String(length=32),
            server_default=sa.text("''"),
            nullable=False,
            comment="设备类型",
        ),
        sa.Column(
            "ipaddr",
            sa.String(length=128),
            server_default=sa.text("''"),
            nullable=False,
            comment="登录IP地址",
        ),
        sa.Column(
            "login_location",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="登录地点",
        ),
        sa.Column(
            "browser",
            sa.String(length=50),
            server_default=sa.text("''"),
            nullable=False,
            comment="浏览器类型",
        ),
        sa.Column(
            "os",
            sa.String(length=50),
            server_default=sa.text("''"),
            nullable=False,
            comment="操作系统",
        ),
        sa.Column(
            "status",
            sa.String(length=1),
            server_default="0",
            nullable=False,
            comment="登录状态（0成功 1失败）",
        ),
        sa.Column(
            "msg",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="提示消息",
        ),
        sa.Column("login_time", sa.DateTime(), nullable=True, comment="访问时间"),
        sa.Column(
            "tenant_id",
            sa.String(length=20),
            server_default="000000",
            nullable=False,
            comment="租户编号",
        ),
        sa.PrimaryKeyConstraint("info_id", name=op.f("pk_sys_logininfor")),
        comment="系统访问记录",
    )
    op.create_index(
        "ix_sys_logininfor_tenant_id_status",
        "sys_logininfor",
        ["tenant_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_sys_logininfor_tenant_id_login_time",
        "sys_logininfor",
        ["tenant_id", "login_time"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_sys_logininfor_tenant_id_login_time",
        table_name="sys_logininfor",
    )
    op.drop_index(
        "ix_sys_logininfor_tenant_id_status",
        table_name="sys_logininfor",
    )
    op.drop_table("sys_logininfor")

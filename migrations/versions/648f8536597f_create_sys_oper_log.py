"""create sys oper log

Revision ID: 648f8536597f
Revises: cf71220fef3d
Create Date: 2026-07-29

创建操作日志记录表。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "648f8536597f"
down_revision: str | Sequence[str] | None = "cf71220fef3d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_oper_log",
        sa.Column(
            "oper_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="日志主键",
        ),
        sa.Column(
            "title",
            sa.String(length=50),
            server_default=sa.text("''"),
            nullable=False,
            comment="模块标题",
        ),
        sa.Column(
            "business_type",
            sa.Integer(),
            server_default="0",
            nullable=False,
            comment="业务类型",
        ),
        sa.Column(
            "method",
            sa.String(length=100),
            server_default=sa.text("''"),
            nullable=False,
            comment="方法名称",
        ),
        sa.Column(
            "request_method",
            sa.String(length=10),
            server_default=sa.text("''"),
            nullable=False,
            comment="请求方式",
        ),
        sa.Column(
            "operator_type",
            sa.Integer(),
            server_default="0",
            nullable=False,
            comment="操作类别",
        ),
        sa.Column(
            "oper_name",
            sa.String(length=50),
            server_default=sa.text("''"),
            nullable=False,
            comment="操作人员",
        ),
        sa.Column(
            "dept_name",
            sa.String(length=50),
            server_default=sa.text("''"),
            nullable=False,
            comment="部门名称",
        ),
        sa.Column(
            "oper_url",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="请求URL",
        ),
        sa.Column(
            "oper_ip",
            sa.String(length=128),
            server_default=sa.text("''"),
            nullable=False,
            comment="主机地址",
        ),
        sa.Column(
            "oper_location",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="操作地点",
        ),
        sa.Column(
            "oper_param",
            sa.String(length=4000),
            server_default=sa.text("''"),
            nullable=False,
            comment="请求参数",
        ),
        sa.Column(
            "json_result",
            sa.String(length=4000),
            server_default=sa.text("''"),
            nullable=False,
            comment="返回参数",
        ),
        sa.Column(
            "status",
            sa.Integer(),
            server_default="0",
            nullable=False,
            comment="操作状态（0正常 1异常）",
        ),
        sa.Column(
            "error_msg",
            sa.String(length=4000),
            server_default=sa.text("''"),
            nullable=False,
            comment="错误消息",
        ),
        sa.Column("oper_time", sa.DateTime(), nullable=True, comment="操作时间"),
        sa.Column(
            "cost_time",
            sa.BigInteger(),
            server_default="0",
            nullable=False,
            comment="消耗时间",
        ),
        sa.Column(
            "tenant_id",
            sa.String(length=20),
            server_default="000000",
            nullable=False,
            comment="租户编号",
        ),
        sa.PrimaryKeyConstraint("oper_id", name=op.f("pk_sys_oper_log")),
        comment="操作日志记录",
    )
    op.create_index(
        "ix_sys_oper_log_tenant_id_business_type",
        "sys_oper_log",
        ["tenant_id", "business_type"],
        unique=False,
    )
    op.create_index(
        "ix_sys_oper_log_tenant_id_status",
        "sys_oper_log",
        ["tenant_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_sys_oper_log_tenant_id_oper_time",
        "sys_oper_log",
        ["tenant_id", "oper_time"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_sys_oper_log_tenant_id_oper_time", table_name="sys_oper_log")
    op.drop_index("ix_sys_oper_log_tenant_id_status", table_name="sys_oper_log")
    op.drop_index("ix_sys_oper_log_tenant_id_business_type", table_name="sys_oper_log")
    op.drop_table("sys_oper_log")

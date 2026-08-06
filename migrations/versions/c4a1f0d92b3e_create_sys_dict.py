"""create sys dict

Revision ID: c4a1f0d92b3e
Revises: 375a450099b0
Create Date: 2026-08-06

创建字典类型表和字典数据表。

两处和 RuoYi 的建表不一样：

- `sys_dict_type` 上的 (tenant_id, dict_type) 唯一约束，RuoYi 也有；这里显式命名，好让降级
  脚本 drop 得到（MySQL 自己编的约束名各环境可能不同）。
- `sys_dict_data` 上加了 (tenant_id, dict_type) 索引。RuoYi 那张表没有，而"按类型取字典"是
  前端每开一个页面就要打几次的查询，没索引就是全表扫。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4a1f0d92b3e"
down_revision: str | Sequence[str] | None = "375a450099b0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_dict_type",
        sa.Column(
            "dict_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="字典主键",
        ),
        sa.Column("dict_name", sa.String(length=100), nullable=False, comment="字典名称"),
        sa.Column("dict_type", sa.String(length=100), nullable=False, comment="字典类型"),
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
        sa.PrimaryKeyConstraint("dict_id", name=op.f("pk_sys_dict_type")),
        sa.UniqueConstraint("tenant_id", "dict_type", name="uq_sys_dict_type_tenant_id_dict_type"),
        comment="字典类型表",
    )
    op.create_table(
        "sys_dict_data",
        sa.Column(
            "dict_code",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="字典编码",
        ),
        sa.Column(
            "dict_sort",
            sa.Integer(),
            server_default="0",
            nullable=False,
            comment="字典排序",
        ),
        sa.Column("dict_label", sa.String(length=100), nullable=False, comment="字典标签"),
        sa.Column("dict_value", sa.String(length=100), nullable=False, comment="字典键值"),
        sa.Column("dict_type", sa.String(length=100), nullable=False, comment="字典类型"),
        sa.Column(
            "css_class",
            sa.String(length=100),
            nullable=True,
            comment="样式属性（其他样式扩展）",
        ),
        sa.Column("list_class", sa.String(length=100), nullable=True, comment="表格回显样式"),
        sa.Column(
            "is_default",
            sa.String(length=1),
            server_default="N",
            nullable=False,
            comment="是否默认（Y是 N否）",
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
        sa.PrimaryKeyConstraint("dict_code", name=op.f("pk_sys_dict_data")),
        comment="字典数据表",
    )
    op.create_index(
        "ix_sys_dict_data_tenant_id_dict_type",
        "sys_dict_data",
        ["tenant_id", "dict_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_sys_dict_data_tenant_id_dict_type", table_name="sys_dict_data")
    op.drop_table("sys_dict_data")
    op.drop_table("sys_dict_type")

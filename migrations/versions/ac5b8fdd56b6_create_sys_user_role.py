"""create sys user role

Revision ID: ac5b8fdd56b6
Revises: e0f42ab14a8d
Create Date: 2026-07-29

创建用户和角色关联表，作为后续初始化关联数据的结构前置。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ac5b8fdd56b6"
down_revision: str | Sequence[str] | None = "e0f42ab14a8d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_user_role",
        sa.Column("user_id", sa.BigInteger(), nullable=False, comment="用户ID"),
        sa.Column("role_id", sa.BigInteger(), nullable=False, comment="角色ID"),
        sa.PrimaryKeyConstraint("user_id", "role_id", name=op.f("pk_sys_user_role")),
        comment="用户和角色关联表",
    )


def downgrade() -> None:
    op.drop_table("sys_user_role")

"""create sys role menu

Revision ID: 65abcb565e93
Revises: 311c23b3f79c
Create Date: 2026-07-29

创建角色和菜单关联表，作为后续初始化关联数据的结构前置。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "65abcb565e93"
down_revision: str | Sequence[str] | None = "311c23b3f79c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_role_menu",
        sa.Column("role_id", sa.BigInteger(), nullable=False, comment="角色ID"),
        sa.Column("menu_id", sa.BigInteger(), nullable=False, comment="菜单ID"),
        sa.PrimaryKeyConstraint("role_id", "menu_id", name=op.f("pk_sys_role_menu")),
        comment="角色和菜单关联表",
    )


def downgrade() -> None:
    op.drop_table("sys_role_menu")

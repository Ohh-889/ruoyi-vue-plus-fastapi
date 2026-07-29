"""create sys user post

Revision ID: 8e9f28f3bba5
Revises: e608691e1bf1
Create Date: 2026-07-29

创建用户和岗位关联表。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8e9f28f3bba5"
down_revision: str | Sequence[str] | None = "e608691e1bf1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_user_post",
        sa.Column("user_id", sa.BigInteger(), nullable=False, comment="用户ID"),
        sa.Column("post_id", sa.BigInteger(), nullable=False, comment="岗位ID"),
        sa.PrimaryKeyConstraint("user_id", "post_id", name=op.f("pk_sys_user_post")),
        comment="用户与岗位关联表",
    )


def downgrade() -> None:
    op.drop_table("sys_user_post")

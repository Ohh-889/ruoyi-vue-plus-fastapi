"""create sys role dept

Revision ID: e608691e1bf1
Revises: 030bd4f23e85
Create Date: 2026-07-29

创建角色和部门关联表。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e608691e1bf1"
down_revision: str | Sequence[str] | None = "030bd4f23e85"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_role_dept",
        sa.Column("role_id", sa.BigInteger(), nullable=False, comment="角色ID"),
        sa.Column("dept_id", sa.BigInteger(), nullable=False, comment="部门ID"),
        sa.PrimaryKeyConstraint("role_id", "dept_id", name=op.f("pk_sys_role_dept")),
        comment="角色和部门关联表",
    )


def downgrade() -> None:
    op.drop_table("sys_role_dept")

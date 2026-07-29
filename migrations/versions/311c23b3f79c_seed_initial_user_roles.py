"""seed initial user roles

Revision ID: 311c23b3f79c
Revises: ac5b8fdd56b6
Create Date: 2026-07-29

初始化默认用户和角色的关联关系。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "311c23b3f79c"
down_revision: str | Sequence[str] | None = "ac5b8fdd56b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_USER_ROLES = [(1, 1), (3, 3), (4, 4)]

sys_user_role = sa.table(
    "sys_user_role",
    sa.column("user_id", sa.BigInteger),
    sa.column("role_id", sa.BigInteger),
)


def upgrade() -> None:
    op.bulk_insert(
        sys_user_role,
        [
            {
                "user_id": user_id,
                "role_id": role_id,
            }
            for user_id, role_id in _USER_ROLES
        ],
    )


def downgrade() -> None:
    op.execute(
        sys_user_role.delete().where(
            sa.or_(
                *[
                    sa.and_(
                        sys_user_role.c.user_id == user_id,
                        sys_user_role.c.role_id == role_id,
                    )
                    for user_id, role_id in _USER_ROLES
                ]
            )
        )
    )

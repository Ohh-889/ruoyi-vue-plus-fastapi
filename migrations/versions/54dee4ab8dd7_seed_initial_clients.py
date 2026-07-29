"""seed initial clients

Revision ID: 54dee4ab8dd7
Revises: 8e9f28f3bba5
Create Date: 2026-07-29

初始化 PC 和 Android 客户端授权配置。

这里使用 sa.table() 描述迁移创建时的历史列，不依赖以后可能发生变化的 ORM 模型。创建时间和
更新时间使用 sys_client 的 CURRENT_TIMESTAMP 默认值。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "54dee4ab8dd7"
down_revision: str | Sequence[str] | None = "8e9f28f3bba5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_CLIENT_IDS = [1, 2]

sys_client = sa.table(
    "sys_client",
    sa.column("id", sa.BigInteger),
    sa.column("client_id", sa.String),
    sa.column("client_key", sa.String),
    sa.column("client_secret", sa.String),
    sa.column("grant_type", sa.String),
    sa.column("device_type", sa.String),
    sa.column("active_timeout", sa.Integer),
    sa.column("timeout", sa.Integer),
    sa.column("status", sa.String),
    sa.column("del_flag", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
    sa.column("update_by", sa.BigInteger),
)


def upgrade() -> None:
    op.bulk_insert(
        sys_client,
        [
            {
                "id": 1,
                "client_id": "e5cd7e4891bf95d1d19206ce24a7b32e",
                "client_key": "pc",
                "client_secret": "pc123",
                "grant_type": "password,social",
                "device_type": "pc",
                "active_timeout": 1800,
                "timeout": 604800,
                "status": "0",
                "del_flag": "0",
                "create_dept": 103,
                "create_by": 1,
                "update_by": 1,
            },
            {
                "id": 2,
                "client_id": "428a8310cd442757ae699df5d894f051",
                "client_key": "app",
                "client_secret": "app123",
                "grant_type": "password,sms,social",
                "device_type": "android",
                "active_timeout": 1800,
                "timeout": 604800,
                "status": "0",
                "del_flag": "0",
                "create_dept": 103,
                "create_by": 1,
                "update_by": 1,
            },
        ],
    )


def downgrade() -> None:
    op.execute(sys_client.delete().where(sys_client.c.id.in_(_CLIENT_IDS)))

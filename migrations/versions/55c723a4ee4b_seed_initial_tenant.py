"""seed initial tenant

Revision ID: 55c723a4ee4b
Revises: fe995a5c583b
Create Date: 2026-07-28 21:32:39.418155

初始化默认租户 000000。

这里使用 sa.table() 描述迁移创建时的历史列，不依赖以后可能发生变化的 ORM 模型。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "55c723a4ee4b"
down_revision: str | Sequence[str] | None = "fe995a5c583b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


sys_tenant = sa.table(
    "sys_tenant",
    sa.column("id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("contact_user_name", sa.String),
    sa.column("contact_phone", sa.String),
    sa.column("company_name", sa.String),
    sa.column("license_number", sa.String),
    sa.column("address", sa.String),
    sa.column("intro", sa.String),
    sa.column("domain", sa.String),
    sa.column("remark", sa.String),
    sa.column("package_id", sa.BigInteger),
    sa.column("expire_time", sa.DateTime),
    sa.column("account_count", sa.Integer),
    sa.column("status", sa.String),
    sa.column("del_flag", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
    sa.column("update_by", sa.BigInteger),
)


def upgrade() -> None:
    op.bulk_insert(
        sys_tenant,
        [
            {
                "id": 1,
                "tenant_id": "000000",
                "contact_user_name": "管理组",
                "contact_phone": "15888888888",
                "company_name": "XXX有限公司",
                "license_number": None,
                "address": None,
                "intro": "多租户通用后台管理管理系统",
                "domain": None,
                "remark": None,
                "package_id": None,
                "expire_time": None,
                "account_count": -1,
                "status": "0",
                "del_flag": "0",
                "create_dept": 103,
                "create_by": 1,
                "update_by": None,
            }
        ],
    )


def downgrade() -> None:
    op.execute(
        sys_tenant.delete().where(
            sa.and_(sys_tenant.c.id == 1, sys_tenant.c.tenant_id == "000000")
        )
    )

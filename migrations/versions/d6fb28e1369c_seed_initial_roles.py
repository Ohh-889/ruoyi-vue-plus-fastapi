"""seed initial roles

Revision ID: d6fb28e1369c
Revises: f196162dac9d
Create Date: 2026-07-29

初始化默认租户的超级管理员和数据权限示例角色。

这里使用 sa.table() 描述迁移创建时的历史列，不依赖以后可能发生变化的 ORM 模型。创建时间和
更新时间使用 sys_role 的 CURRENT_TIMESTAMP 默认值。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d6fb28e1369c"
down_revision: str | Sequence[str] | None = "f196162dac9d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DEFAULT_TENANT_ID = "000000"
ADMIN_DEPT_ID = 103
SUPER_ADMIN_ID = 1
_ROLE_IDS = [1, 3, 4]

sys_role = sa.table(
    "sys_role",
    sa.column("role_id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("role_name", sa.String),
    sa.column("role_key", sa.String),
    sa.column("role_sort", sa.Integer),
    sa.column("data_scope", sa.String),
    sa.column("menu_check_strictly", sa.Boolean),
    sa.column("dept_check_strictly", sa.Boolean),
    sa.column("status", sa.String),
    sa.column("del_flag", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
    sa.column("update_by", sa.BigInteger),
    sa.column("remark", sa.String),
)


def upgrade() -> None:
    op.bulk_insert(
        sys_role,
        [
            {
                "role_id": 1,
                "tenant_id": DEFAULT_TENANT_ID,
                "role_name": "超级管理员",
                "role_key": "superadmin",
                "role_sort": 1,
                "data_scope": "1",
                "menu_check_strictly": True,
                "dept_check_strictly": True,
                "status": "0",
                "del_flag": "0",
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
                "update_by": None,
                "remark": "超级管理员",
            },
            {
                "role_id": 3,
                "tenant_id": DEFAULT_TENANT_ID,
                "role_name": "本部门及以下",
                "role_key": "test1",
                "role_sort": 3,
                "data_scope": "4",
                "menu_check_strictly": True,
                "dept_check_strictly": True,
                "status": "0",
                "del_flag": "0",
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
                "update_by": None,
                "remark": "",
            },
            {
                "role_id": 4,
                "tenant_id": DEFAULT_TENANT_ID,
                "role_name": "仅本人",
                "role_key": "test2",
                "role_sort": 4,
                "data_scope": "5",
                "menu_check_strictly": True,
                "dept_check_strictly": True,
                "status": "0",
                "del_flag": "0",
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
                "update_by": None,
                "remark": "",
            },
        ],
    )


def downgrade() -> None:
    op.execute(
        sys_role.delete().where(
            sa.and_(
                sys_role.c.tenant_id == DEFAULT_TENANT_ID,
                sys_role.c.role_id.in_(_ROLE_IDS),
            )
        )
    )

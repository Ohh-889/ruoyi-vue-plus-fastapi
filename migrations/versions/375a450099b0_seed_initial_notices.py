"""seed initial notices

Revision ID: 375a450099b0
Revises: baa63f4bf3ab
Create Date: 2026-08-06

初始化默认租户的两条示例公告，和 RuoYi 的初始数据一致，新装环境的公告页不是空的。

这里使用 sa.table() 描述迁移创建时的历史列，不依赖以后可能发生变化的 ORM 模型。创建时间和
更新时间使用 sys_notice 的 CURRENT_TIMESTAMP 默认值。

接管一个已经有数据的库时用 `alembic stamp head` 跳过，别让它往里插。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "375a450099b0"
down_revision: str | Sequence[str] | None = "baa63f4bf3ab"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DEFAULT_TENANT_ID = "000000"
ADMIN_DEPT_ID = 103
SUPER_ADMIN_ID = 1
_NOTICE_IDS = [1, 2]

sys_notice = sa.table(
    "sys_notice",
    sa.column("notice_id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("notice_title", sa.String),
    sa.column("notice_type", sa.String),
    sa.column("notice_content", sa.Text),
    sa.column("status", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
    sa.column("update_by", sa.BigInteger),
    sa.column("remark", sa.String),
)


def upgrade() -> None:
    op.bulk_insert(
        sys_notice,
        [
            {
                "notice_id": 1,
                "tenant_id": DEFAULT_TENANT_ID,
                "notice_title": "温馨提醒：2018-07-01 新版本发布啦",
                "notice_type": "2",
                "notice_content": "新版本内容",
                "status": "0",
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
                "update_by": None,
                "remark": "管理员",
            },
            {
                "notice_id": 2,
                "tenant_id": DEFAULT_TENANT_ID,
                "notice_title": "维护通知：2018-07-01 系统凌晨维护",
                "notice_type": "1",
                "notice_content": "维护内容",
                "status": "0",
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
                "update_by": None,
                "remark": "管理员",
            },
        ],
    )


def downgrade() -> None:
    op.execute(
        sys_notice.delete().where(
            sa.and_(
                sys_notice.c.tenant_id == DEFAULT_TENANT_ID,
                sys_notice.c.notice_id.in_(_NOTICE_IDS),
            )
        )
    )

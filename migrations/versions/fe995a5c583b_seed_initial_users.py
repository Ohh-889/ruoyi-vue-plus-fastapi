"""seed initial users

Revision ID: fe995a5c583b
Revises: 826c453e07e3
Create Date: 2026-07-28 21:25:00.561069

初始系统用户：超级管理员和两个数据权限测试账号。

这里使用 sa.table() 描述迁移创建时的历史列，不依赖以后可能发生变化的 ORM 模型。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "fe995a5c583b"
down_revision: str | Sequence[str] | None = "826c453e07e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_USER_IDS = [1, 3, 4]

sys_user = sa.table(
    "sys_user",
    sa.column("user_id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("dept_id", sa.BigInteger),
    sa.column("username", sa.String),
    sa.column("nickname", sa.String),
    sa.column("user_type", sa.String),
    sa.column("email", sa.String),
    sa.column("phonenumber", sa.String),
    sa.column("sex", sa.String),
    sa.column("avatar", sa.BigInteger),
    sa.column("password", sa.String),
    sa.column("status", sa.String),
    sa.column("del_flag", sa.String),
    sa.column("login_ip", sa.String),
    sa.column("login_date", sa.DateTime),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
    sa.column("created_at", sa.DateTime),
    sa.column("update_by", sa.BigInteger),
    sa.column("updated_at", sa.DateTime),
    sa.column("remark", sa.String),
)


def upgrade() -> None:
    now = sa.func.current_timestamp()
    op.execute(
        sys_user.insert().values(
            [
                {
                    "user_id": 1,
                    "tenant_id": "000000",
                    "dept_id": 103,
                    "username": "admin",
                    "nickname": "疯狂的狮子Li",
                    "user_type": "sys_user",
                    "email": "crazyLionLi@163.com",
                    "phonenumber": "15888888888",
                    "sex": "1",
                    "avatar": None,
                    "password": (
                        "$2a$10$7JB720yubVSZvUI0rEqK/"
                        ".VqGOZTH.ulu33dHOiBE8ByOhJIrdAu2"
                    ),
                    "status": "0",
                    "del_flag": "0",
                    "login_ip": "127.0.0.1",
                    "login_date": now,
                    "create_dept": 103,
                    "create_by": 1,
                    "created_at": now,
                    "update_by": None,
                    "updated_at": now,
                    "remark": "管理员",
                },
                {
                    "user_id": 3,
                    "tenant_id": "000000",
                    "dept_id": 108,
                    "username": "test",
                    "nickname": "本部门及以下 密码666666",
                    "user_type": "sys_user",
                    "email": "",
                    "phonenumber": "",
                    "sex": "0",
                    "avatar": None,
                    "password": (
                        "$2a$10$b8yUzN0C71sbz.PhNOCgJe"
                        ".Tu1yWC3RNrTyjSQ8p1W0.aaUXUJ.Ne"
                    ),
                    "status": "0",
                    "del_flag": "0",
                    "login_ip": "127.0.0.1",
                    "login_date": now,
                    "create_dept": 103,
                    "create_by": 1,
                    "created_at": now,
                    "update_by": 3,
                    "updated_at": now,
                    "remark": None,
                },
                {
                    "user_id": 4,
                    "tenant_id": "000000",
                    "dept_id": 102,
                    "username": "test1",
                    "nickname": "仅本人 密码666666",
                    "user_type": "sys_user",
                    "email": "",
                    "phonenumber": "",
                    "sex": "0",
                    "avatar": None,
                    "password": (
                        "$2a$10$b8yUzN0C71sbz.PhNOCgJe"
                        ".Tu1yWC3RNrTyjSQ8p1W0.aaUXUJ.Ne"
                    ),
                    "status": "0",
                    "del_flag": "0",
                    "login_ip": "127.0.0.1",
                    "login_date": now,
                    "create_dept": 103,
                    "create_by": 1,
                    "created_at": now,
                    "update_by": 4,
                    "updated_at": now,
                    "remark": None,
                },
            ]
        )
    )


def downgrade() -> None:
    op.execute(sys_user.delete().where(sys_user.c.user_id.in_(_USER_IDS)))

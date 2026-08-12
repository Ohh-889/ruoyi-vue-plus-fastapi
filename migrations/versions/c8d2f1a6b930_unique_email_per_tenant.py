"""unique email per tenant

Revision ID: c8d2f1a6b930
Revises: b7c41d0e59a2
Create Date: 2026-08-12

给 (tenant_id, email) 加唯一索引。邮箱验证码登录靠它才能确定登进哪个账号：没有约束的时候
同一个邮箱可以有多行，登录取的是数据库先返回的那一行，谁收到码谁都进得去。

顺带做两件清洗，都是不需要人来判断的：

1. 邮箱统一成去空白 + 转小写，空串转成 NULL。应用侧从现在起按这个形式写、也按这个形式查
   （`app/core/emailaddr.py`），存量数据不跟上就查不到自己。建库脚本给没填邮箱的用户写的是
   空串，不转成 NULL 的话第二行直接撞索引。
2. 已经软删除的行把邮箱归档成 `原值#<user_id>`，和账号名一个做法。不腾位置的话一个删掉的
   账号会永久占着它的邮箱，那个人重新入职就再也建不出来，而冲突的那行业务查询看不见。

还有一种冲突这里不碰：两行都没删、邮箱又一样。留谁的没有确定答案，猜一个比失败更糟，所以
这条迁移在那种库上会直接失败。先跑这句找出来处理掉再重来：

    SELECT tenant_id, LOWER(TRIM(email)) AS email, COUNT(*)
    FROM sys_user
    WHERE del_flag = '0' AND TRIM(COALESCE(email, '')) <> ''
    GROUP BY tenant_id, LOWER(TRIM(email))
    HAVING COUNT(*) > 1;
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8d2f1a6b930"
down_revision: str | Sequence[str] | None = "b7c41d0e59a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# sys_user.email 的列宽。归档值要截进这个长度，写死是因为迁移不该跟着应用常量一起变。
_EMAIL_MAX_LENGTH = 50
_ARCHIVED_SEPARATOR = "#"
_DELETED = "1"
_CONSTRAINT = "uq_sys_user_tenant_id_email"

sys_user = sa.table(
    "sys_user",
    sa.column("user_id", sa.BigInteger),
    sa.column("email", sa.String),
    sa.column("del_flag", sa.String),
)


def upgrade() -> None:
    op.execute(
        sys_user.update().values(
            email=sa.func.nullif(sa.func.lower(sa.func.trim(sys_user.c.email)), "")
        )
    )

    # type_ 要显式给：func 的返回类型默认是 NullType，那样 + 会渲染成算术加法而不是字符串
    # 拼接，MySQL 上不报错，只是把邮箱静默换成一个 0。
    suffix = _ARCHIVED_SEPARATOR + sa.cast(sys_user.c.user_id, sa.String)
    kept = sa.func.substr(
        sys_user.c.email,
        1,
        _EMAIL_MAX_LENGTH - sa.func.length(suffix, type_=sa.Integer),
        type_=sa.String,
    )
    op.execute(
        sys_user.update()
        .where(sys_user.c.del_flag == _DELETED, sys_user.c.email.is_not(None))
        .values(email=kept + suffix)
    )

    op.create_unique_constraint(_CONSTRAINT, "sys_user", ["tenant_id", "email"])


def downgrade() -> None:
    # 只回退约束。清洗过的邮箱回不去，也不该回去：原来的大小写和空串没有任何一处代码还认。
    op.drop_constraint(_CONSTRAINT, "sys_user", type_="unique")

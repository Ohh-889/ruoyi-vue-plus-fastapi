"""unique phone per tenant

Revision ID: a3f9c15d7e26
Revises: c8d2f1a6b930
Create Date: 2026-08-12

给 (tenant_id, phonenumber) 加唯一索引，和邮箱那条（c8d2f1a6b930）一个道理：短信验证码登录
靠它才能确定登进哪个账号，没有约束的时候同一个号码可以有多行，登录取的是数据库先返回的那
一行，谁收到码谁都进得去。RuoYi 的表结构上没有这条。

顺带做三件事，都是不需要人来判断的：

1. 号码去空白，空串转成 NULL。建库脚本给没填手机号的用户写的是空串（`fe995a5c583b` 里的
   test / test1 两行就是），不转成 NULL 的话第二行直接撞索引。
2. 列宽从 11 放到 32。归档要在号码后面接 `#<user_id>`，11 位的列截出位置就把号码本身截没了。
3. 已经软删除的行把号码归档成 `原值#<user_id>`，和账号名、邮箱一个做法。不腾位置的话一个删
   掉的账号会永久占着它的号码，那个人重新入职就再也建不出来，而冲突的那行业务查询看不见。

还有一种冲突这里不碰：两行都没删、号码又一样。留谁的没有确定答案，猜一个比失败更糟，所以
这条迁移在那种库上会直接失败。先跑这句找出来处理掉再重来：

    SELECT tenant_id, TRIM(phonenumber) AS phonenumber, COUNT(*)
    FROM sys_user
    WHERE del_flag = '0' AND TRIM(COALESCE(phonenumber, '')) <> ''
    GROUP BY tenant_id, TRIM(phonenumber)
    HAVING COUNT(*) > 1;
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3f9c15d7e26"
down_revision: str | Sequence[str] | None = "c8d2f1a6b930"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# 放宽之后的 sys_user.phonenumber 列宽。归档值要截进这个长度，写死是因为迁移不该跟着应用
# 常量一起变。
_PHONE_MAX_LENGTH = 32
_ARCHIVED_SEPARATOR = "#"
_DELETED = "1"
_CONSTRAINT = "uq_sys_user_tenant_id_phonenumber"

sys_user = sa.table(
    "sys_user",
    sa.column("user_id", sa.BigInteger),
    sa.column("phonenumber", sa.String),
    sa.column("del_flag", sa.String),
)


def upgrade() -> None:
    op.execute(
        sys_user.update().values(
            phonenumber=sa.func.nullif(sa.func.trim(sys_user.c.phonenumber), "")
        )
    )

    # existing_comment 要带上：MySQL 的 MODIFY COLUMN 是整列重写，不重复给注释就等于把它删了。
    op.alter_column(
        "sys_user",
        "phonenumber",
        existing_type=sa.String(length=11),
        type_=sa.String(length=_PHONE_MAX_LENGTH),
        existing_nullable=True,
        existing_comment="手机号码",
    )

    # type_ 要显式给：func 的返回类型默认是 NullType，那样 + 会渲染成算术加法而不是字符串
    # 拼接，MySQL 上不报错，只是把号码静默换成一个 0。
    suffix = _ARCHIVED_SEPARATOR + sa.cast(sys_user.c.user_id, sa.String)
    kept = sa.func.substr(
        sys_user.c.phonenumber,
        1,
        _PHONE_MAX_LENGTH - sa.func.length(suffix, type_=sa.Integer),
        type_=sa.String,
    )
    op.execute(
        sys_user.update()
        .where(sys_user.c.del_flag == _DELETED, sys_user.c.phonenumber.is_not(None))
        .values(phonenumber=kept + suffix)
    )

    op.create_unique_constraint(_CONSTRAINT, "sys_user", ["tenant_id", "phonenumber"])


def downgrade() -> None:
    # 只回退约束。列宽留着：缩回 11 会把上面归档过的号码截断，而多出来的那 21 个字符不碍着
    # 任何人。清洗过的号码同样回不去，也不该回去，空串没有一处代码还认。
    op.drop_constraint(_CONSTRAINT, "sys_user", type_="unique")

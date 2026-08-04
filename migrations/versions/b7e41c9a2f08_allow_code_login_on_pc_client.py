"""allow code login on pc client

Revision ID: b7e41c9a2f08
Revises: 1169f93de290
Create Date: 2026-08-04

给 PC 端开通邮箱和手机验证码登录。

`sys_client.grant_type` 决定"这个端开通了什么"，`GrantType` 枚举决定"服务端做了什么"，
两者都满足才登得进来。服务端已经实现了这两种方式，而 PC 端那一行还是建库时的
`password,social`，不补上的话前端登录页拿到的是"该客户端未开通此授权类型"。

Android 端建库时就带着 sms，这里不动它。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e41c9a2f08"
down_revision: str | Sequence[str] | None = "1169f93de290"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_PC_CLIENT_ID = "e5cd7e4891bf95d1d19206ce24a7b32e"
_OLD_GRANT_TYPE = "password,social"
_NEW_GRANT_TYPE = "password,sms,email,social"

sys_client = sa.table(
    "sys_client",
    sa.column("client_id", sa.String),
    sa.column("grant_type", sa.String),
)


def upgrade() -> None:
    # 带上原值做条件：这一列可能已经被使用者按自己的需要改过，那种情况下不该覆盖掉他的配置
    op.execute(
        sys_client.update()
        .where(
            sys_client.c.client_id == _PC_CLIENT_ID,
            sys_client.c.grant_type == _OLD_GRANT_TYPE,
        )
        .values(grant_type=_NEW_GRANT_TYPE)
    )


def downgrade() -> None:
    op.execute(
        sys_client.update()
        .where(
            sys_client.c.client_id == _PC_CLIENT_ID,
            sys_client.c.grant_type == _NEW_GRANT_TYPE,
        )
        .values(grant_type=_OLD_GRANT_TYPE)
    )

"""disable seeded credentials

Revision ID: b5aa2d3d0324
Revises: e2b7c4d19f06
Create Date: 2026-12-22 02:23:58.162201

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
# 只比较历史种子数据的字节指纹。MySQL 默认排序规则会忽略 bcrypt 字符串的大小写差异。
_ADMIN_HASH = "7e2b630aacbff3e74c2008a8975ef784f36740dc9e85060feb9c515aa298fad6"
_DEMO_HASH = "8e970aeb31fa126ae7af1f7c9df7366d6a15d63b0aaff425d41864cfc5f1ab48"
_ADMIN_EMAIL = "aece63f1b382ff49133b06fdbaafb9a5fc9f05bbab9eacbf4f1903648d38277f"
_ADMIN_PHONE = "298a778d946f0d9dcfb5da9306af3992ed36dc5495c2e4ff8b0caa474997f1d5"
_DEMO_NICKNAMES = (
    "de19eb95ecffca35cd869f74831eb9919bbab3bea6dc691c53485df91c2e3dad",
    "1d28abe655e9b06432c209bd88a4fe05538d38318e0be204a007742f9bb38fea",
)
_IMPORT_PASSWORD = "8d969eef6ecad3c29a3a629280e686cf0c3f5d5a86aff3ca12020c923adc6c92"
_IMPORT_REMARK = "8c7fe4022dfcd78e85738e3e9373aeff48739150e98bcd8070d650f8a4f4eb3a"


# revision identifiers, used by Alembic.
revision: str = 'b5aa2d3d0324'
down_revision: Union[str, Sequence[str], None] = 'e2b7c4d19f06'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    users = sa.table(
        "sys_user",
        sa.column("tenant_id", sa.String),
        sa.column("user_id", sa.BigInteger),
        sa.column("status", sa.String),
        sa.column("del_flag", sa.String),
        sa.column("password", sa.String),
        sa.column("email", sa.String),
        sa.column("phonenumber", sa.String),
        sa.column("nickname", sa.String),
    )
    u = users.c
    seed_admin = sa.and_(u.tenant_id == "000000", u.user_id == 1, u.del_flag == "0")
    seed_demo = sa.and_(u.tenant_id == "000000", u.user_id.in_((3, 4)), u.del_flag == "0")

    # 只有原来启用、仍使用预置凭据的超管能通过初始化命令激活。手工停用的不能重新开启。
    op.execute(
        users.update()
        .where(seed_admin, u.status == "0", sa.func.sha2(u.password, 256) == _ADMIN_HASH)
        .values(password="!pending-admin-setup", status="1")
    )
    op.execute(
        users.update()
        .where(sa.or_(
            sa.and_(seed_admin, sa.func.sha2(u.password, 256) == _ADMIN_HASH),
            sa.and_(seed_demo, sa.func.sha2(u.password, 256) == _DEMO_HASH),
        ))
        .values(password="", status="1")
    )

    # 手机和邮箱都能单独登录。保留用户后来绑定的地址，仅解绑种子数据自带的示例地址。
    op.execute(
        users.update()
        .where(seed_admin, sa.func.sha2(sa.func.lower(sa.func.trim(u.email)), 256) == _ADMIN_EMAIL)
        .values(email=None)
    )
    op.execute(
        users.update()
        .where(seed_admin, sa.func.sha2(u.phonenumber, 256) == _ADMIN_PHONE)
        .values(phonenumber=None)
    )
    op.execute(
        users.update()
        .where(seed_demo, sa.func.sha2(u.nickname, 256).in_(_DEMO_NICKNAMES))
        .values(nickname="数据权限示例")
    )

    # 创建租户会复制内置参数，新租户中的主键各不相同。
    configs = sa.table(
        "sys_config",
        sa.column("config_key", sa.String),
        sa.column("config_type", sa.String),
        sa.column("config_value", sa.String),
        sa.column("remark", sa.String),
    )
    c = configs.c
    initial = sa.and_(c.config_type == "Y", c.config_key == "sys.user.initPassword")
    op.execute(
        configs.update()
        .where(initial, sa.func.sha2(c.config_value, 256) == _IMPORT_PASSWORD)
        .values(config_value="")
    )
    op.execute(
        configs.update()
        .where(initial, sa.func.sha2(c.remark, 256) == _IMPORT_REMARK)
        .values(remark="留空时由部署配置决定，默认不设置密码")
    )


def downgrade() -> None:
    """Downgrade schema."""
    # 凭据失效不可逆。降级也不恢复公开的密码和示例联系方式。
    pass

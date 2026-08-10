"""create sys oss config

Revision ID: b7c41d0e59a2
Revises: a1c9d4e77b02
Create Date: 2026-08-10

创建对象存储配置表，并灌入 RuoYi 的四条初始配置。

主键 1~4 是内置配置，代码里按 id 拦住删除（`SYSTEM_CONFIG_IDS`）。四条只有 minio 那条
`status='0'`（是默认），另外三条是占位模板 —— AccessKey 填的是 `XXXXXXXXXXXXXXX`，改成真的
之前用不了，这点和 RuoYi 一致。

**不搬 RuoYi 的第 5 条 `image`**：它和第 1 条连的是同一个 MinIO，只是多个 `image` 前缀，
属于示范用法而不是初始数据；留着会让"内置配置"这个概念多一个说不清的成员。

`secret_key` 是明文列。这张表的读写权限要按"等同于对象存储的账号密码"来管。

这里使用 sa.table() 描述迁移创建时的历史列，不依赖以后可能发生变化的 ORM 模型。

接管一个已经有数据的库时用 `alembic stamp head` 跳过，别让它往里插。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7c41d0e59a2"
down_revision: str | Sequence[str] | None = "a1c9d4e77b02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DEFAULT_TENANT_ID = "000000"
ADMIN_DEPT_ID = 103
SUPER_ADMIN_ID = 1

# 桶权限：1 = 公开读写。四条初始配置都给公开，和 RuoYi 一致 —— 私有桶要每次签临时地址，
# 装完就想传张图看看效果的人会以为坏了。
PUBLIC_POLICY = "1"
IS_DEFAULT = "0"
NOT_DEFAULT = "1"

sys_oss_config = sa.table(
    "sys_oss_config",
    sa.column("oss_config_id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("config_key", sa.String),
    sa.column("access_key", sa.String),
    sa.column("secret_key", sa.String),
    sa.column("bucket_name", sa.String),
    sa.column("prefix", sa.String),
    sa.column("endpoint", sa.String),
    sa.column("domain", sa.String),
    sa.column("is_https", sa.String),
    sa.column("region", sa.String),
    sa.column("access_policy", sa.String),
    sa.column("status", sa.String),
    sa.column("ext1", sa.String),
    sa.column("remark", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
)

# (id, config_key, access_key, secret_key, bucket_name, endpoint, region, status)
_CONFIGS = [
    (1, "minio", "skroc", "skroc123", "skroc", "127.0.0.1:9000", "", IS_DEFAULT),
    (
        2,
        "qiniu",
        "XXXXXXXXXXXXXXX",
        "XXXXXXXXXXXXXXX",
        "skroc",
        "s3-cn-north-1.qiniucs.com",
        "",
        NOT_DEFAULT,
    ),
    (
        3,
        "aliyun",
        "XXXXXXXXXXXXXXX",
        "XXXXXXXXXXXXXXX",
        "skroc",
        "oss-cn-beijing.aliyuncs.com",
        "",
        NOT_DEFAULT,
    ),
    (
        4,
        "qcloud",
        "XXXXXXXXXXXXXXX",
        "XXXXXXXXXXXXXXX",
        "skroc-1240000000",
        "cos.ap-beijing.myqcloud.com",
        "ap-beijing",
        NOT_DEFAULT,
    ),
]


def upgrade() -> None:
    op.create_table(
        "sys_oss_config",
        sa.Column(
            "oss_config_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="主键",
        ),
        sa.Column(
            "config_key",
            sa.String(length=20),
            server_default=sa.text("''"),
            nullable=False,
            comment="配置key",
        ),
        sa.Column(
            "access_key",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="accessKey",
        ),
        sa.Column(
            "secret_key",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="秘钥",
        ),
        sa.Column(
            "bucket_name",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="桶名称",
        ),
        sa.Column(
            "prefix",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="前缀",
        ),
        sa.Column(
            "endpoint",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="访问站点",
        ),
        sa.Column(
            "domain",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="自定义域名",
        ),
        sa.Column(
            "is_https",
            sa.String(length=1),
            server_default="N",
            nullable=False,
            comment="是否https（Y=是,N=否）",
        ),
        sa.Column(
            "region",
            sa.String(length=255),
            server_default=sa.text("''"),
            nullable=False,
            comment="域",
        ),
        sa.Column(
            "access_policy",
            sa.String(length=1),
            server_default=PUBLIC_POLICY,
            nullable=False,
            comment="桶权限类型(0private 1public 2custom)",
        ),
        sa.Column(
            "status",
            sa.String(length=1),
            server_default=NOT_DEFAULT,
            nullable=False,
            comment="是否默认（0=是,1=否）",
        ),
        sa.Column("ext1", sa.String(length=255), nullable=True, comment="扩展字段"),
        sa.Column("remark", sa.String(length=500), nullable=True, comment="备注"),
        sa.Column(
            "tenant_id",
            sa.String(length=20),
            server_default="000000",
            nullable=False,
            comment="租户编号",
        ),
        sa.Column("create_dept", sa.BigInteger(), nullable=True, comment="创建部门"),
        sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建者"),
        sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新者"),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="创建时间",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="更新时间",
        ),
        sa.PrimaryKeyConstraint("oss_config_id", name=op.f("pk_sys_oss_config")),
        sa.UniqueConstraint(
            "tenant_id", "config_key", name="uq_sys_oss_config_tenant_id_config_key"
        ),
        comment="对象存储配置表",
    )

    op.bulk_insert(
        sys_oss_config,
        [
            {
                "oss_config_id": config_id,
                "tenant_id": DEFAULT_TENANT_ID,
                "config_key": config_key,
                "access_key": access_key,
                "secret_key": secret_key,
                "bucket_name": bucket_name,
                "prefix": "",
                "endpoint": endpoint,
                "domain": "",
                "is_https": "N",
                "region": region,
                "access_policy": PUBLIC_POLICY,
                "status": status,
                "ext1": "",
                "remark": None,
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
            }
            for config_id, config_key, access_key, secret_key, bucket_name, endpoint, region, status in _CONFIGS
        ],
    )


def downgrade() -> None:
    op.drop_table("sys_oss_config")

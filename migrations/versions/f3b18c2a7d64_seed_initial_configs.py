"""seed initial configs

Revision ID: f3b18c2a7d64
Revises: a1c7d5e93b40
Create Date: 2026-08-08

初始化默认租户的参数，键名、键值和主键都照搬 RuoYi 的初始数据：迁过来的前端和存量脚本按
`configKey` 读这些开关，改一个键名就有一处读不到。

主键的空档（缺 4、6~10）也照搬。补齐会让两边的库对不上，排查时多一层换算。

五条都是内置参数（`config_type = 'Y'`），删不掉，键值照常允许改。

**其中三条目前还没有代码读**：`sys.index.skinName`、`sys.index.sideTheme` 是 RuoYi 前端的
主题设置，本项目的前端不一定认；`sys.oss.previewListResource` 要等 oss 模块接上预览。

另外两条是代码真的按键名读的：`sys.account.registerUser` 是注册开关，`sys.user.initPassword`
是导入用户的初始密码。这里的键值和 `REGISTER_ENABLED` / `USER_IMPORT_DEFAULT_PASSWORD` 的默认
值一致，所以装出来的库两条路读到的是同一个东西——那两个环境变量只在这条迁移没跑过的库上兜底。

这里使用 sa.table() 描述迁移创建时的历史列，不依赖以后可能发生变化的 ORM 模型。创建时间和
更新时间使用表上的 CURRENT_TIMESTAMP 默认值。

接管一个已经有数据的库时用 `alembic stamp head` 跳过，别让它往里插。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f3b18c2a7d64"
down_revision: str | Sequence[str] | None = "a1c7d5e93b40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DEFAULT_TENANT_ID = "000000"
ADMIN_DEPT_ID = 103
SUPER_ADMIN_ID = 1
BUILTIN = "Y"

sys_config = sa.table(
    "sys_config",
    sa.column("config_id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("config_name", sa.String),
    sa.column("config_key", sa.String),
    sa.column("config_value", sa.String),
    sa.column("config_type", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
    sa.column("remark", sa.String),
)

# (config_id, config_name, config_key, config_value, remark)
_CONFIGS = [
    (
        1,
        "主框架页-默认皮肤样式名称",
        "sys.index.skinName",
        "skin-blue",
        "蓝色 skin-blue、绿色 skin-green、紫色 skin-purple、红色 skin-red、黄色 skin-yellow",
    ),
    (2, "用户管理-账号初始密码", "sys.user.initPassword", "123456", "初始化密码 123456"),
    (
        3,
        "主框架页-侧边栏主题",
        "sys.index.sideTheme",
        "theme-dark",
        "深色主题theme-dark，浅色主题theme-light",
    ),
    (
        5,
        "账号自助-是否开启用户注册功能",
        "sys.account.registerUser",
        "false",
        "是否开启注册用户功能（true开启，false关闭）",
    ),
    (11, "OSS预览列表资源开关", "sys.oss.previewListResource", "true", "true:开启, false:关闭"),
]


def upgrade() -> None:
    op.bulk_insert(
        sys_config,
        [
            {
                "config_id": config_id,
                "tenant_id": DEFAULT_TENANT_ID,
                "config_name": config_name,
                "config_key": config_key,
                "config_value": config_value,
                "config_type": BUILTIN,
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
                "remark": remark,
            }
            for config_id, config_name, config_key, config_value, remark in _CONFIGS
        ],
    )


def downgrade() -> None:
    op.execute(
        sys_config.delete().where(
            sa.and_(
                sys_config.c.tenant_id == DEFAULT_TENANT_ID,
                sys_config.c.config_id.in_([row[0] for row in _CONFIGS]),
            )
        )
    )

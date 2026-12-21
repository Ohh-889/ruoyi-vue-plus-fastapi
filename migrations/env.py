"""Alembic 运行环境。

连接串从 `app.config` 读，不写进 alembic.ini —— 那个文件要进 git，生产密码不能躺在里面。

引擎在这里直接建，不走 `async_engine_from_config`：alembic.ini 是 configparser，值里的
`%` 会被当成插值语法，密码里有 `%` 就会在启动时报 InterpolationSyntaxError。
"""

import asyncio
from logging.config import fileConfig

from alembic import context
from alembic.migration import MigrationContext
from sqlalchemy import Column, pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings
from app.infra.db import Base

# 每个业务模块的 ORM 模型都要在这里 import 一次，只导入不使用（下面的 noqa 就是为此）。
# 漏掉一个，autogenerate 在 metadata 里看不见那张表，会把它当成"库里多出来的表"生成
# drop_table —— 一条把数据删干净的迁移，而且 review 时看起来完全正常。
# 模块多起来之后这份清单挪进 app/bootstrap/。
from app.modules.client import models as client_models  # noqa: F401
from app.modules.config import models as config_models  # noqa: F401
from app.modules.dept import models as dept_models  # noqa: F401
from app.modules.dict import models as dict_models  # noqa: F401
from app.modules.logininfor import models as logininfor_models  # noqa: F401
from app.modules.menu import models as menu_models  # noqa: F401
from app.modules.notice import models as notice_models  # noqa: F401
from app.modules.notification import models as notification_models  # noqa: F401
from app.modules.operlog import models as operlog_models  # noqa: F401
from app.modules.oss import models as oss_models  # noqa: F401
from app.modules.post import models as post_models  # noqa: F401
from app.modules.role import models as role_models  # noqa: F401
from app.modules.tenant import models as tenant_models  # noqa: F401
from app.modules.user import models as user_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _compare_server_default(
    ctx: MigrationContext,
    _inspected_column: Column,
    _model_column: Column,
    database_default: str | None,
    _model_default: object,
    rendered_default: str | None,
) -> bool | None:
    """MySQL 将早期迁移中的空串和当前时间表达式展开，其他差异交给方言判断。"""
    if ctx.dialect.name == "mysql" and (database_default, rendered_default) in {
        ("(_utf8mb4'')", "''"),
        ("(now())", "CURRENT_TIMESTAMP"),
    }:
        return False
    return None


def _configure(connection: Connection | None = None) -> None:
    """在线迁移复用当前事务，离线模式只靠 URL 确定 SQL 方言。"""
    context.configure(
        connection=connection,
        url=get_settings().database_url if connection is None else None,
        literal_binds=connection is None,
        dialect_opts={"paramstyle": "named"} if connection is None else None,
        target_metadata=target_metadata,
        # 默认只比对列的增删，改了类型或长度不会生成迁移。列宽改小会静默截断数据，
        # 这种改动必须能被 autogenerate 发现。
        compare_type=True,
        compare_server_default=_compare_server_default,
    )


def run_migrations_offline() -> None:
    """只生成 SQL 不执行，用于把迁移交给 DBA 审核。"""
    _configure()

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    _configure(connection=connection)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    # NullPool：迁移是一次性进程，连完就退，留着连接池没有意义
    connectable = create_async_engine(get_settings().database_url, poolclass=pool.NullPool)

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

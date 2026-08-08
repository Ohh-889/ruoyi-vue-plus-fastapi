"""把默认租户的参数配置补进别的租户。

租户隔离的监听器要真的装上：这段代码同时做两件方向相反的事——跨租户读源租户（显式关掉过滤），
按上下文写目标租户（靠过滤自动填）。装不上时两件事都"成功"，只是全写进了同一家。
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db.scoping import install_tenant_scoping, uninstall_orm_scoping
from app.modules.config.cache import ConfigCache
from app.modules.config.models import Config
from app.modules.config.provisioning import ConfigProvisioning
from app.modules.config.repository import ConfigRepository
from tests.modules.config.conftest import a_config

OTHER_TENANT = "000042"


@pytest.fixture
def scoping() -> Iterator[None]:
    install_tenant_scoping()

    yield

    # 监听器挂在 Session 类上是全进程生效的，不卸干净别的用例也开始被补条件
    uninstall_orm_scoping()


@pytest.fixture
def provisioning(session: AsyncSession, cache: ConfigCache) -> ConfigProvisioning:
    return ConfigProvisioning(session, ConfigRepository(session), cache)


def owned_by(tenant_id: str, row: Config) -> Config:
    row.tenant_id = tenant_id
    return row


async def store(session: AsyncSession, *rows: Config) -> None:
    session.add_all(rows)
    await session.commit()


async def entries_of(session: AsyncSession, tenant_id: str) -> list[tuple[str, str]]:
    stmt = (
        select(Config.config_key, Config.config_value)
        .where(Config.tenant_id == tenant_id)
        .order_by(Config.config_key)
        .execution_options(skip_tenant_filter=True)
    )
    return [(key, value) for key, value in await session.execute(stmt)]


async def test_a_fresh_tenant_gets_the_whole_source_set(
    session: AsyncSession, provisioning: ConfigProvisioning, scoping: None
) -> None:
    await store(
        session,
        a_config(1, config_key="sys.user.initPassword", config_value="123456"),
        a_config(2, config_key="sys.index.skinName", config_value="skin-blue"),
    )

    touched = await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )
    await session.commit()

    assert touched == {OTHER_TENANT}
    assert await entries_of(session, OTHER_TENANT) == [
        ("sys.index.skinName", "skin-blue"),
        ("sys.user.initPassword", "123456"),
    ]


async def test_a_value_the_tenant_customised_is_not_overwritten(
    session: AsyncSession, provisioning: ConfigProvisioning, scoping: None
) -> None:
    """按键名判重，所以租户改成自己的值之后同步不会覆盖回默认值——那正是租户级参数存在的理由。"""
    await store(
        session,
        a_config(1, config_key="sys.user.initPassword", config_value="123456"),
        owned_by(
            OTHER_TENANT,
            a_config(2, config_key="sys.user.initPassword", config_value="tenant-own"),
        ),
    )

    await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )
    await session.commit()

    assert await entries_of(session, OTHER_TENANT) == [("sys.user.initPassword", "tenant-own")]


async def test_only_the_newly_added_keys_come_over(
    session: AsyncSession, provisioning: ConfigProvisioning, scoping: None
) -> None:
    await store(
        session,
        a_config(1, config_key="sys.user.initPassword", config_value="123456"),
        a_config(2, config_key="sys.index.skinName", config_value="skin-blue"),
        owned_by(
            OTHER_TENANT,
            a_config(3, config_key="sys.user.initPassword", config_value="tenant-own"),
        ),
    )

    await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )
    await session.commit()

    assert await entries_of(session, OTHER_TENANT) == [
        ("sys.index.skinName", "skin-blue"),
        ("sys.user.initPassword", "tenant-own"),
    ]


async def test_the_source_tenants_rows_are_left_untouched(
    session: AsyncSession, provisioning: ConfigProvisioning, scoping: None
) -> None:
    await store(session, a_config(1, config_key="sys.user.initPassword", config_value="123456"))

    await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )
    await session.commit()

    assert await entries_of(session, DEFAULT_TENANT_ID) == [("sys.user.initPassword", "123456")]


async def test_a_tenant_that_needs_nothing_is_not_reported_as_touched(
    session: AsyncSession, provisioning: ConfigProvisioning, scoping: None
) -> None:
    """返回的是"该清谁的缓存"，把没动过的租户算进去等于白清一次。"""
    await store(
        session,
        a_config(1, config_key="sys.user.initPassword"),
        owned_by(OTHER_TENANT, a_config(2, config_key="sys.user.initPassword")),
    )

    touched = await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )

    assert touched == set()


async def test_an_empty_source_writes_nothing(
    session: AsyncSession, provisioning: ConfigProvisioning, scoping: None
) -> None:
    touched = await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )

    assert touched == set()
    assert await entries_of(session, OTHER_TENANT) == []

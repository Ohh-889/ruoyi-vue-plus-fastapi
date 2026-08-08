"""把默认租户的字典补进别的租户。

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
from app.modules.dict.cache import DictCache
from app.modules.dict.models import DictData, DictType
from app.modules.dict.provisioning import DictProvisioning
from app.modules.dict.repository import DictDataRepository, DictTypeRepository
from tests.modules.dict.conftest import a_data, a_type, store

OTHER_TENANT = "000042"
THIRD_TENANT = "000043"


@pytest.fixture
def scoping() -> Iterator[None]:
    install_tenant_scoping()

    yield

    # 监听器挂在 Session 类上是全进程生效的，不卸干净别的用例也开始被补条件
    uninstall_orm_scoping()


@pytest.fixture
def provisioning(session: AsyncSession, cache: DictCache) -> DictProvisioning:
    return DictProvisioning(
        session, DictTypeRepository(session), DictDataRepository(session), cache
    )


def owned_by(tenant_id: str, row: DictType | DictData) -> DictType | DictData:
    row.tenant_id = tenant_id
    return row


async def types_of(session: AsyncSession, tenant_id: str) -> list[str]:
    stmt = (
        select(DictType.dict_type)
        .where(DictType.tenant_id == tenant_id)
        .order_by(DictType.dict_type)
        .execution_options(skip_tenant_filter=True)
    )
    return list(await session.scalars(stmt))


async def values_of(session: AsyncSession, tenant_id: str) -> list[str]:
    stmt = (
        select(DictData.dict_value)
        .where(DictData.tenant_id == tenant_id)
        .order_by(DictData.dict_value)
        .execution_options(skip_tenant_filter=True)
    )
    return list(await session.scalars(stmt))


async def test_a_fresh_tenant_gets_the_whole_source_set(
    session: AsyncSession, provisioning: DictProvisioning, scoping: None
) -> None:
    await store(session, a_type(1), a_data(1, dict_value="0"), a_data(2, dict_value="1"))

    touched = await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )
    await session.commit()

    assert touched == {OTHER_TENANT}
    assert await types_of(session, OTHER_TENANT) == ["sys_normal_disable"]
    assert await values_of(session, OTHER_TENANT) == ["0", "1"]


async def test_the_source_tenants_rows_are_left_untouched(
    session: AsyncSession, provisioning: DictProvisioning, scoping: None
) -> None:
    await store(session, a_type(1), a_data(1, dict_value="0"))

    await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )
    await session.commit()

    assert await values_of(session, DEFAULT_TENANT_ID) == ["0"]


async def test_an_entry_the_tenant_already_has_is_not_duplicated(
    session: AsyncSession, provisioning: DictProvisioning, scoping: None
) -> None:
    """判重看的是键值不是标签：部署方改过文案时，按标签判会再插一条重复的选项进去。"""
    await store(
        session,
        a_type(1),
        a_data(1, dict_value="0", dict_label="正常"),
        owned_by(OTHER_TENANT, a_type(2)),
        owned_by(OTHER_TENANT, a_data(2, dict_value="0", dict_label="启用")),
    )

    await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )
    await session.commit()

    assert await values_of(session, OTHER_TENANT) == ["0"]


async def test_only_the_newly_added_entries_come_over(
    session: AsyncSession, provisioning: DictProvisioning, scoping: None
) -> None:
    """这条接口是"补齐"不是"覆盖成和默认租户一样"，所以租户自己删掉的那项不会被补回来。"""
    await store(
        session,
        a_type(1),
        a_data(1, dict_value="0"),
        a_data(2, dict_value="1"),
        owned_by(OTHER_TENANT, a_type(2)),
        owned_by(OTHER_TENANT, a_data(3, dict_value="0")),
    )

    await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )
    await session.commit()

    assert await values_of(session, OTHER_TENANT) == ["0", "1"]


async def test_a_tenant_that_needs_nothing_is_not_reported_as_touched(
    session: AsyncSession, provisioning: DictProvisioning, scoping: None
) -> None:
    """返回的是"该清谁的缓存"，把没动过的租户算进去等于白清一次。"""
    await store(
        session,
        a_type(1),
        a_data(1, dict_value="0"),
        owned_by(OTHER_TENANT, a_type(2)),
        owned_by(OTHER_TENANT, a_data(2, dict_value="0")),
    )

    touched = await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )

    assert touched == set()


async def test_each_target_only_gets_what_it_is_missing(
    session: AsyncSession, provisioning: DictProvisioning, scoping: None
) -> None:
    await store(
        session,
        a_type(1),
        a_data(1, dict_value="0"),
        a_data(2, dict_value="1"),
        owned_by(OTHER_TENANT, a_type(2)),
        owned_by(OTHER_TENANT, a_data(3, dict_value="0")),
    )

    await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT, THIRD_TENANT]
    )
    await session.commit()

    assert await values_of(session, OTHER_TENANT) == ["0", "1"]
    assert await values_of(session, THIRD_TENANT) == ["0", "1"]


async def test_an_empty_source_writes_nothing(
    session: AsyncSession, provisioning: DictProvisioning, scoping: None
) -> None:
    touched = await provisioning.copy_missing(
        source_tenant_id=DEFAULT_TENANT_ID, target_tenant_ids=[OTHER_TENANT]
    )

    assert touched == set()
    assert await types_of(session, OTHER_TENANT) == []

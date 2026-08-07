"""参数配置用例：查重、内置参数保护、以及缓存什么时候失效。"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow
from app.modules.config.cache import ConfigCache
from app.modules.config.constants import ConfigType
from app.modules.config.exceptions import (
    BuiltinConfigNotDeletable,
    ConfigKeyDuplicated,
    ConfigNotFound,
)
from app.modules.config.listing import ConfigCriteria
from app.modules.config.models import Config
from app.modules.config.service import ConfigDraft, ConfigService
from tests.modules.config.conftest import a_config, store


def a_draft(**overrides: object) -> ConfigDraft:
    fields: dict[str, object] = {
        "config_name": "账号初始密码",
        "config_key": "sys.user.initPassword",
        "config_value": "123456",
        "config_type": ConfigType.CUSTOM,
        "remark": None,
    }
    fields.update(overrides)
    return ConfigDraft(**fields)  # type: ignore[arg-type]


async def rows_in(session: AsyncSession) -> list[Config]:
    return list((await session.scalars(select(Config))).all())


async def test_a_new_config_is_stored_and_gets_a_creation_time(
    service: ConfigService, session: AsyncSession
) -> None:
    view = await service.create(a_draft())

    assert view.id > 0
    assert view.created_at is not None
    assert len(await rows_in(session)) == 1


async def test_a_key_someone_already_took_is_refused(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(session, a_config(1))

    with pytest.raises(ConfigKeyDuplicated):
        await service.create(a_draft())

    assert len(await rows_in(session)) == 1


async def test_a_config_can_keep_its_own_key_while_being_edited(
    service: ConfigService, session: AsyncSession
) -> None:
    """查重要排除自己那一行，否则改个备注都会撞上"键名已存在"。"""
    await store(session, a_config(1))

    view = await service.update(1, a_draft(remark="改过备注"))

    assert view.remark == "改过备注"


async def test_editing_a_config_into_another_ones_key_is_refused(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(session, a_config(1), a_config(2, config_key="sys.account.registerUser"))

    with pytest.raises(ConfigKeyDuplicated):
        await service.update(2, a_draft(config_key="sys.user.initPassword"))


async def test_an_unknown_id_is_a_not_found(service: ConfigService) -> None:
    with pytest.raises(ConfigNotFound):
        await service.get(404)


async def test_reading_a_key_that_was_never_configured_gives_an_empty_string(
    service: ConfigService,
) -> None:
    assert await service.value_of("sys.nobody.configured") == ""


async def test_a_configured_key_reads_back_its_value(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(session, a_config(1))

    assert await service.value_of("sys.user.initPassword") == "123456"


async def test_a_key_nobody_configured_is_cached_too(
    service: ConfigService, cache: ConfigCache
) -> None:
    """不缓存的话，代码里一个写错的键名会让每次调用都打一次库。"""
    await service.value_of("sys.typo")

    assert await cache.get("sys.typo") == ""


async def test_creating_a_config_drops_the_empty_string_someone_cached(
    service: ConfigService, cache: ConfigCache
) -> None:
    """代码先按键名读、管理员后补配置的顺序很常见，漏了这一步新参数要等 TTL 才生效。"""
    await service.value_of("sys.user.initPassword")

    await service.create(a_draft())

    assert await service.value_of("sys.user.initPassword") == "123456"


async def test_changing_a_value_takes_effect_on_the_next_read(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(session, a_config(1))
    await service.value_of("sys.user.initPassword")

    await service.update(1, a_draft(config_value="654321"))

    assert await service.value_of("sys.user.initPassword") == "654321"


async def test_renaming_a_key_drops_both_the_old_and_the_new_cache(
    service: ConfigService, session: AsyncSession
) -> None:
    """旧 key 指向一个已经不存在的参数，新 key 可能被缓存成过空串。"""
    await store(session, a_config(1))
    await service.value_of("sys.user.initPassword")
    await service.value_of("sys.user.password")

    await service.update(1, a_draft(config_key="sys.user.password"))

    assert await service.value_of("sys.user.initPassword") == ""
    assert await service.value_of("sys.user.password") == "123456"


async def test_update_by_key_only_touches_the_value(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(session, a_config(1, remark="初始化密码", config_type=ConfigType.BUILTIN))

    view = await service.update_value("sys.user.initPassword", "654321")

    assert view.config_value == "654321"
    assert (view.config_name, view.remark, view.config_type) == (
        "账号初始密码",
        "初始化密码",
        ConfigType.BUILTIN,
    )


async def test_update_by_key_on_a_key_nobody_configured_is_a_not_found(
    service: ConfigService,
) -> None:
    """RuoYi 那边落到一句"操作失败"，调用方分不出是键名写错了还是别的。"""
    with pytest.raises(ConfigNotFound):
        await service.update_value("sys.typo", "1")


async def test_deleting_a_config_drops_its_cached_value(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(session, a_config(1))
    await service.value_of("sys.user.initPassword")

    await service.delete([1])

    assert await service.value_of("sys.user.initPassword") == ""


async def test_a_builtin_config_cannot_be_deleted(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(session, a_config(1, config_type=ConfigType.BUILTIN))

    with pytest.raises(BuiltinConfigNotDeletable):
        await service.delete([1])

    assert len(await rows_in(session)) == 1


async def test_a_builtin_config_can_still_have_its_value_changed(
    service: ConfigService, session: AsyncSession
) -> None:
    """删不掉不等于改不了——能改才是配置的意义。"""
    await store(session, a_config(1, config_type=ConfigType.BUILTIN))

    view = await service.update_value("sys.user.initPassword", "654321")

    assert view.config_value == "654321"


async def test_one_missing_id_stops_the_whole_batch(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(session, a_config(1))

    with pytest.raises(ConfigNotFound):
        await service.delete([1, 404])

    assert len(await rows_in(session)) == 1


async def test_one_builtin_config_stops_the_whole_batch(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(
        session, a_config(1), a_config(2, config_key="sys.x", config_type=ConfigType.BUILTIN)
    )

    with pytest.raises(BuiltinConfigNotDeletable):
        await service.delete([1, 2])

    assert len(await rows_in(session)) == 2


async def test_the_list_filters_by_name_and_key_loosely(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(
        session,
        a_config(1),
        a_config(2, config_name="注册开关", config_key="sys.account.registerUser"),
    )

    result = await service.list_configs(ConfigCriteria(config_key="account"), PageWindow(1, 10))

    assert [view.id for view in result.records] == [2]


async def test_the_list_filters_builtin_configs_exactly(
    service: ConfigService, session: AsyncSession
) -> None:
    await store(
        session,
        a_config(1),
        a_config(2, config_key="sys.x", config_type=ConfigType.BUILTIN),
    )

    result = await service.list_configs(
        ConfigCriteria(config_type=ConfigType.BUILTIN), PageWindow(1, 10)
    )

    assert [view.id for view in result.records] == [2]


async def test_the_export_walks_every_page(service: ConfigService, session: AsyncSession) -> None:
    await store(session, *(a_config(i, config_key=f"sys.k{i}") for i in range(1, 6)))

    pages = [page async for page in service.iter_export_pages(ConfigCriteria(), size=2)]

    assert [len(page) for page in pages] == [2, 2, 1]


async def test_refreshing_the_cache_empties_it(
    service: ConfigService, session: AsyncSession, cache: ConfigCache
) -> None:
    await store(session, a_config(1))
    await service.value_of("sys.user.initPassword")

    await service.refresh_cache()

    assert await cache.get("sys.user.initPassword") is None

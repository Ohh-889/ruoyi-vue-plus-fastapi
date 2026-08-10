"""存储配置用例：配置名查重、默认配置只能有一条、内置配置删不掉、缓存什么时候失效。"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.oss import AccessPolicy
from app.modules.oss.cache import OssConfigCache
from app.modules.oss.constants import ConfigStatus, HttpsFlag
from app.modules.oss.exceptions import (
    BuiltinOssConfigNotDeletable,
    OssConfigKeyDuplicated,
    OssConfigNotFound,
)
from app.modules.oss.models import OssConfig
from app.modules.oss.service import OssConfigDraft, OssConfigService
from app.modules.oss.storage import to_storage_config
from tests.modules.oss.conftest import an_oss_config, store


def a_draft(**overrides: object) -> OssConfigDraft:
    fields: dict[str, object] = {
        "config_key": "minio",
        "access_key": "skroc",
        "secret_key": "skroc123",
        "bucket_name": "skroc",
        "endpoint": "127.0.0.1:9000",
        "access_policy": AccessPolicy.PUBLIC,
        "prefix": "",
        "domain": "",
        "is_https": HttpsFlag.NO,
        "region": "",
        "status": ConfigStatus.SPARE,
        "ext1": None,
        "remark": None,
    }
    fields.update(overrides)
    return OssConfigDraft(**fields)  # type: ignore[arg-type]


async def rows_in(session: AsyncSession) -> list[OssConfig]:
    return list((await session.scalars(select(OssConfig).order_by(OssConfig.id))).all())


async def test_a_new_config_is_stored_and_gets_a_creation_time(
    config_service: OssConfigService, session: AsyncSession
) -> None:
    view = await config_service.create(a_draft())

    assert view.id > 0
    assert view.created_at is not None
    assert len(await rows_in(session)) == 1


async def test_the_response_never_carries_the_secret_key(
    config_service: OssConfigService,
) -> None:
    view = await config_service.create(a_draft(secret_key="super-secret"))

    assert not hasattr(view, "secret_key")
    assert "super-secret" not in str(view)


async def test_a_config_key_someone_already_took_is_refused(
    config_service: OssConfigService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(1))

    with pytest.raises(OssConfigKeyDuplicated):
        await config_service.create(a_draft())

    assert len(await rows_in(session)) == 1


async def test_a_config_can_keep_its_own_key_while_being_edited(
    config_service: OssConfigService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(1))

    view = await config_service.update(1, a_draft(bucket_name="renamed"))

    assert view.bucket_name == "renamed"


async def test_creating_a_default_config_demotes_the_previous_one(
    config_service: OssConfigService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(1, status=ConfigStatus.DEFAULT))

    await config_service.create(a_draft(config_key="aliyun", status=ConfigStatus.DEFAULT))

    rows = await rows_in(session)
    assert [row.status for row in rows] == [ConfigStatus.SPARE, ConfigStatus.DEFAULT]


async def test_switching_the_default_leaves_exactly_one(
    config_service: OssConfigService, session: AsyncSession
) -> None:
    await store(
        session,
        an_oss_config(1, status=ConfigStatus.DEFAULT),
        an_oss_config(2, config_key="aliyun", status=ConfigStatus.SPARE),
    )

    await config_service.change_status(2, ConfigStatus.DEFAULT)

    rows = await rows_in(session)
    assert [row.status for row in rows] == [ConfigStatus.SPARE, ConfigStatus.DEFAULT]


async def test_a_builtin_config_cannot_be_deleted(
    config_service: OssConfigService, session: AsyncSession
) -> None:
    """历史文件的 service 列指着它，删了那些文件就再也找不到桶。"""
    await store(session, an_oss_config(1))

    with pytest.raises(BuiltinOssConfigNotDeletable):
        await config_service.delete([1])

    assert len(await rows_in(session)) == 1


async def test_deleting_a_batch_with_a_missing_id_deletes_nothing(
    config_service: OssConfigService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(9, config_key="custom"))

    with pytest.raises(OssConfigNotFound):
        await config_service.delete([9, 404])

    assert len(await rows_in(session)) == 1


async def test_editing_a_config_drops_its_cached_copy(
    config_service: OssConfigService, session: AsyncSession, cache: OssConfigCache
) -> None:
    """不失效的话，下一次上传还会用缓存里那份旧配置，传进旧桶。"""
    await store(session, an_oss_config(1))
    await cache.put(to_storage_config((await rows_in(session))[0]))

    await config_service.update(1, a_draft(bucket_name="renamed"))

    assert await cache.get("minio") is None


async def test_changing_the_default_drops_the_cached_default_key(
    config_service: OssConfigService, session: AsyncSession, cache: OssConfigCache
) -> None:
    await store(session, an_oss_config(1), an_oss_config(2, config_key="aliyun"))
    await cache.put_default_key("minio")

    await config_service.change_status(2, ConfigStatus.DEFAULT)

    assert await cache.get_default_key() is None

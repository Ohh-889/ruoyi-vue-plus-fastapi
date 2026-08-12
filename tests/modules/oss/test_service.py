"""文件用例：上传传去哪、下载读得回来、删除两边都删、私有桶签临时地址。"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow
from app.infra.oss import AccessPolicy, OssObjectNotFound
from app.modules.oss.constants import ConfigStatus
from app.modules.oss.exceptions import (
    DefaultOssConfigMissing,
    EmptyUploadFile,
    OssNotFound,
    UploadFileTooLarge,
)
from app.modules.oss.listing import OssCriteria
from app.modules.oss.models import Oss
from app.modules.oss.service import OssService, UploadCommand
from tests.infra.redis.conftest import FakePrefixedRedis
from tests.modules.oss.conftest import (
    MAX_UPLOAD_BYTES,
    BytesSource,
    RecordingConnector,
    a_user,
    an_oss,
    an_oss_config,
    store,
)


def an_upload(
    *, name: str = "头像.png", data: bytes = b"png-bytes", content_type: str | None = "image/png"
) -> UploadCommand:
    return UploadCommand(
        original_name=name, content_type=content_type, size=len(data), source=BytesSource(data)
    )


async def rows_in(session: AsyncSession) -> list[Oss]:
    return list((await session.scalars(select(Oss))).all())


async def count_queries(session: AsyncSession, service: OssService, page: PageWindow) -> int:
    """数一次 `list_files` 发了几条查询。"""
    seen: list[object] = []

    def record(context: object) -> None:
        seen.append(context)

    event.listen(session.sync_session, "do_orm_execute", record)
    try:
        await service.list_files(OssCriteria(), page)
    finally:
        event.remove(session.sync_session, "do_orm_execute", record)
    return len(seen)


async def count_redis_commands(
    redis: FakePrefixedRedis, service: OssService, page: PageWindow
) -> int:
    """数一次 `list_files` 往 redis 发了几条命令。

    从 `execute_command` 上数，是因为要守的东西在这一层：存储配置命中的是 redis 缓存，逐行
    解析不会多查一次库，只会多一次往返。
    """
    seen: list[object] = []
    original = redis.execute_command

    async def record(*args: object, **kwargs: object) -> object:
        seen.append(args[0])
        return await original(*args, **kwargs)

    redis.execute_command = record  # type: ignore[method-assign]
    try:
        await service.list_files(OssCriteria(), page)
    finally:
        del redis.execute_command  # type: ignore[attr-defined]
    return len(seen)


async def test_an_upload_lands_in_the_default_bucket_and_gets_a_record(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    await store(session, an_oss_config(1))

    view = await service.upload(an_upload())

    storage = connector.storages[0]
    assert storage.objects[view.file_name] == b"png-bytes"
    assert view.original_name == "头像.png"
    assert view.file_suffix == ".png"
    assert view.service == "minio"
    assert len(await rows_in(session)) == 1


async def test_the_object_key_carries_the_configured_prefix_and_the_suffix(
    service: OssService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(1, prefix="image"))

    view = await service.upload(an_upload())

    assert view.file_name.startswith("image/")
    assert view.file_name.endswith(".png")


async def test_the_stored_size_and_content_type_go_into_ext1(
    service: OssService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(1))

    view = await service.upload(an_upload(data=b"1234"))

    assert json.loads(view.ext1 or "{}") == {"fileSize": 4, "contentType": "image/png"}


async def test_a_file_without_a_name_is_refused(service: OssService, session: AsyncSession) -> None:
    await store(session, an_oss_config(1))

    with pytest.raises(EmptyUploadFile):
        await service.upload(an_upload(name=""))

    assert await rows_in(session) == []


async def test_a_file_over_the_limit_is_refused_before_it_is_read(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    await store(session, an_oss_config(1))

    with pytest.raises(UploadFileTooLarge):
        await service.upload(an_upload(data=b"x" * (MAX_UPLOAD_BYTES + 1)))

    assert connector.storages == []


async def test_uploading_without_a_default_config_fails_loudly(service: OssService) -> None:
    with pytest.raises(DefaultOssConfigMissing):
        await service.upload(an_upload())


async def test_a_public_bucket_keeps_the_plain_url(
    service: OssService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(1, access_policy=AccessPolicy.PUBLIC))

    view = await service.upload(an_upload())

    assert view.url == f"http://127.0.0.1:9000/skroc/{view.file_name}"


async def test_a_private_bucket_gets_a_temporary_url(
    service: OssService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(1, access_policy=AccessPolicy.PRIVATE))

    view = await service.upload(an_upload())

    assert view.url.startswith("https://signed.example.com/")


async def test_a_file_whose_config_is_gone_still_lists_with_its_stored_url(
    service: OssService, session: AsyncSession
) -> None:
    """配置被删了不该让整个列表页 500，用户看到的是一个点不开的链接。"""
    await store(session, an_oss(1, service_key="removed"))

    result = await service.list_files(OssCriteria(), PageWindow(1, 10))

    assert result.records[0].url == "http://127.0.0.1:9000/skroc/2026/08/10/abc123.png"


async def test_a_broken_config_only_costs_the_rows_that_use_it(
    service: OssService, session: AsyncSession
) -> None:
    """同一页里配置好的那几行照常签地址，不跟着坏的那行一起退回库里的 URL。"""
    await store(session, an_oss_config(1, access_policy=AccessPolicy.PRIVATE))
    await store(session, an_oss(1), an_oss(2, service_key="removed"))

    result = await service.list_files(OssCriteria(), PageWindow(1, 10))
    urls = {view.id: view.url for view in result.records}

    assert urls[1].startswith("https://signed.example.com/")
    assert urls[2] == "http://127.0.0.1:9000/skroc/2026/08/10/abc123.png"


async def test_a_download_reads_the_object_back(service: OssService, session: AsyncSession) -> None:
    await store(session, an_oss_config(1))
    uploaded = await service.upload(an_upload(data=b"hello"))

    view, stream = await service.open_download(uploaded.id)

    assert view.original_name == "头像.png"
    assert stream.content_length == 5
    assert b"".join([chunk async for chunk in stream.chunks]) == b"hello"


async def test_downloading_a_record_whose_object_is_gone_says_so(
    service: OssService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(1), an_oss(1))

    with pytest.raises(OssObjectNotFound):
        await service.open_download(1)


async def test_downloading_an_unknown_id_is_a_not_found(service: OssService) -> None:
    with pytest.raises(OssNotFound):
        await service.open_download(404)


async def test_deleting_removes_the_object_and_the_record(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    await store(session, an_oss_config(1))
    uploaded = await service.upload(an_upload())

    await service.delete([uploaded.id])

    assert connector.storages[0].deleted == [uploaded.file_name]
    assert await rows_in(session) == []


async def test_deleting_a_batch_with_a_missing_id_deletes_nothing(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    await store(session, an_oss_config(1))
    uploaded = await service.upload(an_upload())

    with pytest.raises(OssNotFound):
        await service.delete([uploaded.id, 404])

    assert connector.storages[0].deleted == []
    assert len(await rows_in(session)) == 1


async def test_files_from_different_configs_go_back_to_their_own_bucket(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    """默认配置后来改了，历史文件仍然回到当初存它的那个桶。"""
    await store(
        session,
        an_oss_config(1, config_key="minio", status=ConfigStatus.SPARE),
        an_oss_config(2, config_key="aliyun", bucket_name="other", status=ConfigStatus.DEFAULT),
        an_oss(1, service_key="minio"),
    )

    await service.delete([1])

    buckets = {storage.config.config_key for storage in connector.storages}
    assert buckets == {"minio"}


async def test_list_by_ids_skips_the_ones_that_are_gone(
    service: OssService, session: AsyncSession
) -> None:
    await store(session, an_oss_config(1), an_oss(1))

    views = await service.list_by_ids([1, 404])

    assert [view.id for view in views] == [1]


async def test_the_list_shows_who_uploaded_each_file(
    service: OssService, session: AsyncSession
) -> None:
    await store(session, a_user(1, "admin"), an_oss_config(1))
    await store(session, an_oss(1, create_by=1), an_oss(2, create_by=None))

    page = await service.list_files(OssCriteria(), PageWindow(1, 10))
    named = [(view.id, view.create_by_name) for view in page.records]

    # 定时任务和脚本写进来的文件没有操作人，那一列留空串，不留 null
    assert named == [(1, "admin"), (2, "")]


async def test_the_query_count_does_not_grow_with_the_page(
    service: OssService, session: AsyncSession
) -> None:
    """逐行去查账号名的话，一页 10 条就多 10 次单行查询。RuoYi 的 @Translation 正是如此。

    比的是两个页长的查询次数而不是一个固定值：固定值会被别处多出来的一条查询带崩，而这里
    要守的是"次数跟行数无关"。
    """
    await store(session, a_user(1, "admin"), a_user(2, "alice"), an_oss_config(1))
    await store(session, *(an_oss(index, create_by=1 + index % 2) for index in range(1, 6)))
    # 先跑一次，把存储配置的缓存暖上，否则第一次会多一条查配置的
    await service.list_files(OssCriteria(), PageWindow(1, 1))

    one_row = await count_queries(session, service, PageWindow(1, 1))
    five_rows = await count_queries(session, service, PageWindow(1, 10))

    assert (one_row, five_rows) == (3, 3)  # count + 取这一页 + 一次把账号名查齐


async def test_the_redis_round_trips_do_not_grow_with_the_page(
    service: OssService, session: AsyncSession, redis: FakePrefixedRedis
) -> None:
    """逐行解析存储配置的话，一页 5 条就是 5 次 redis 往返。

    和账号名那条一样比两个页长：守的是"往返次数跟行数无关"，不是某个固定值。
    """
    await store(session, an_oss_config(1, access_policy=AccessPolicy.PRIVATE))
    await store(session, *(an_oss(index) for index in range(1, 6)))
    # 先跑一次把配置缓存暖上，否则第一次会多一次回填的写
    await service.list_files(OssCriteria(), PageWindow(1, 1))

    one_row = await count_redis_commands(redis, service, PageWindow(1, 1))
    five_rows = await count_redis_commands(redis, service, PageWindow(1, 10))

    assert (one_row, five_rows) == (1, 1)  # 这一页只用到一份配置，只读一次缓存

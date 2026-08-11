"""前端直传：签发凭证 → 前端把字节送进桶 → 回来确认登记。

`FakeStorage.receive()` 站的是"前端真的传上去了"那一步，它不经过任何后端代码 —— 直传的
整个意义就是那段字节不流过本进程。
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.oss.constants import DIRECT_UPLOAD_TTL
from app.modules.oss.exceptions import (
    EmptyUploadFile,
    UploadedObjectMissing,
    UploadFileTooLarge,
    UploadTicketExpired,
)
from app.modules.oss.service import OssService, PrepareUploadCommand
from tests.modules.oss.conftest import (
    MAX_DIRECT_BYTES,
    RecordingConnector,
    a_user,
    an_oss_config,
    store,
)


def a_request(
    *, name: str = "年报.pdf", size: int | None = 4096, content_type: str | None = "application/pdf"
) -> PrepareUploadCommand:
    return PrepareUploadCommand(original_name=name, content_type=content_type, size=size)


async def test_a_ticket_carries_the_form_fields_the_bucket_will_check(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    await store(session, an_oss_config(1))

    ticket = await service.prepare_upload(a_request())

    assert ticket.token
    assert ticket.fields["Content-Type"] == "application/pdf"
    assert ticket.max_bytes == MAX_DIRECT_BYTES
    assert ticket.expires_in == int(DIRECT_UPLOAD_TTL.total_seconds())
    # 上限要签进凭证，否则桶那边没有任何东西拦得住超大的请求
    signed_key, signed_limit, _ = connector.storages[0].presigned[0]
    assert (signed_key, signed_limit) == (ticket.fields["key"], MAX_DIRECT_BYTES)


async def test_signing_a_ticket_touches_neither_the_bucket_nor_the_table(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    """签发只是本地计算。这一步就写库的话，用户点了取消会留下一条指向空气的记录。"""
    await store(session, an_oss_config(1))

    await service.prepare_upload(a_request())

    assert connector.storages[0].objects == {}
    assert (await service.list_by_ids([1, 2, 3])) == []


async def test_confirming_registers_what_the_bucket_actually_holds(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    """大小取桶报的实际值，不取签发时客户端说的 —— 客户端可以撒谎，桶不会。"""
    await store(session, a_user(1, "admin"), an_oss_config(1))
    ticket = await service.prepare_upload(a_request(size=4096))
    connector.storages[0].receive(ticket.fields["key"], b"x" * 111, "application/pdf")

    view = await service.confirm_upload(ticket.token)

    assert view.file_name == ticket.fields["key"]
    assert view.original_name == "年报.pdf"
    assert view.file_suffix == ".pdf"
    assert json.loads(view.ext1 or "{}") == {"fileSize": 111, "contentType": "application/pdf"}


async def test_confirming_without_uploading_registers_nothing(
    service: OssService, session: AsyncSession
) -> None:
    """登记出来的会是一条列得出来、点开 404 的死链。"""
    await store(session, an_oss_config(1))
    ticket = await service.prepare_upload(a_request())

    with pytest.raises(UploadedObjectMissing):
        await service.confirm_upload(ticket.token)

    assert (await service.list_by_ids([1])) == []


async def test_a_ticket_cannot_be_confirmed_twice(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    """能确认两次就会有两条记录指向同一个对象，删掉其中一条另一条就成了死链。"""
    await store(session, an_oss_config(1))
    ticket = await service.prepare_upload(a_request())
    connector.storages[0].receive(ticket.fields["key"], b"x" * 10)
    await service.confirm_upload(ticket.token)

    with pytest.raises(UploadTicketExpired):
        await service.confirm_upload(ticket.token)


async def test_an_unknown_token_is_refused(service: OssService, session: AsyncSession) -> None:
    await store(session, an_oss_config(1))

    with pytest.raises(UploadTicketExpired):
        await service.confirm_upload("0" * 32)


async def test_two_tickets_never_share_an_object_key(
    service: OssService, session: AsyncSession
) -> None:
    """撞了 key 的话，后传的文件会盖掉前一条记录指向的内容。"""
    await store(session, an_oss_config(1))

    first = await service.prepare_upload(a_request())
    second = await service.prepare_upload(a_request())

    assert first.fields["key"] != second.fields["key"]
    assert first.token != second.token


async def test_the_direct_limit_is_not_the_relay_limit(
    service: OssService, session: AsyncSession
) -> None:
    """直传的字节不经过本进程，凭什么按中转那条路的上限卡。"""
    await store(session, an_oss_config(1))

    ticket = await service.prepare_upload(a_request(size=MAX_DIRECT_BYTES))

    assert ticket.max_bytes == MAX_DIRECT_BYTES


async def test_an_oversized_file_is_refused_before_the_ticket_is_signed(
    service: OssService, session: AsyncSession
) -> None:
    """签了再让桶拒，用户要等整个文件传完才知道不行。"""
    await store(session, an_oss_config(1))

    with pytest.raises(UploadFileTooLarge):
        await service.prepare_upload(a_request(size=MAX_DIRECT_BYTES + 1))


async def test_a_file_without_a_name_is_refused(service: OssService, session: AsyncSession) -> None:
    await store(session, an_oss_config(1))

    with pytest.raises(EmptyUploadFile):
        await service.prepare_upload(a_request(name=""))


async def test_a_file_goes_back_to_the_config_it_was_signed_for(
    service: OssService, session: AsyncSession, connector: RecordingConnector
) -> None:
    """签发和确认之间默认配置被人改了，这个文件仍然要回到当初签给它的那个桶。"""
    await store(session, an_oss_config(1, config_key="minio"))
    ticket = await service.prepare_upload(a_request())
    connector.storages[0].receive(ticket.fields["key"], b"x" * 10)
    await store(
        session,
        an_oss_config(2, config_key="aliyun", bucket_name="other"),
    )

    view = await service.confirm_upload(ticket.token)

    assert view.service == "minio"

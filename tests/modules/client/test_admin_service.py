"""客户端管理的增删改，连内存 sqlite。"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.client.exceptions import (
    ClientDisabled,
    ClientKeyDuplicated,
    ClientNotFound,
    ClientRecordNotFound,
)
from app.modules.client.models import Client
from app.modules.client.service import ClientAdminService, ClientDraft, ClientService
from app.shared.enums import Status

from .conftest import PC_CLIENT_ID, make_client


def a_draft(**overrides: object) -> ClientDraft:
    fields: dict[str, object] = {
        "client_key": "pc",
        "client_secret": "pc123",
        "grant_types": ("password", "social"),
        "device_type": "pc",
        "active_timeout": 1800,
        "timeout": 604800,
        "status": Status.NORMAL,
    }
    fields.update(overrides)
    return ClientDraft(**fields)  # type: ignore[arg-type]


async def rows_of(session: AsyncSession) -> list[Client]:
    return list((await session.scalars(select(Client).order_by(Client.id))).all())


async def test_creating_a_client_derives_its_client_id_from_key_and_secret(
    admin: ClientAdminService, session: AsyncSession
) -> None:
    view = await admin.create(a_draft())

    stored = await rows_of(session)
    assert [row.client_id for row in stored] == [view.client_id]
    # 算法和 RuoYi 的 SecureUtil.md5(clientKey + clientSecret) 一致
    assert view.client_id == "2ce0a4f4bf6c4a854a97a5ddfd941ebb"


async def test_creating_a_client_stores_the_grant_types_joined(
    admin: ClientAdminService, session: AsyncSession
) -> None:
    await admin.create(a_draft(grant_types=("password", "sms")))

    assert [row.grant_type for row in await rows_of(session)] == ["password,sms"]


async def test_a_created_client_can_immediately_log_in(
    admin: ClientAdminService, service: ClientService
) -> None:
    """建完这一行就该能用它登录，中间没有别的开关。"""
    view = await admin.create(a_draft())

    assert view.client_id is not None
    await service.ensure_grant_allowed(view.client_id, "password")


async def test_a_duplicate_client_key_is_refused(
    admin: ClientAdminService, session: AsyncSession
) -> None:
    session.add(make_client(client_key="pc"))
    await session.commit()

    with pytest.raises(ClientKeyDuplicated):
        await admin.create(a_draft(client_key="pc"))


async def test_a_soft_deleted_row_does_not_hold_its_key(
    admin: ClientAdminService, session: AsyncSession
) -> None:
    deleted = make_client(client_key="pc")
    deleted.mark_deleted()
    session.add(deleted)
    await session.commit()

    view = await admin.create(a_draft(client_key="pc"))

    assert view.client_key == "pc"


async def test_updating_keeps_the_client_id_it_was_created_with(
    admin: ClientAdminService, session: AsyncSession
) -> None:
    """已经装出去的端拿的就是这一串，改秘钥不能把它们挡在门外。"""
    created = await admin.create(a_draft())

    updated = await admin.update(created.id, a_draft(client_secret="pc456"))

    assert updated.client_id == created.client_id
    assert [row.client_secret for row in await rows_of(session)] == ["pc456"]


async def test_updating_a_client_may_keep_its_own_key(admin: ClientAdminService) -> None:
    created = await admin.create(a_draft(client_key="pc"))

    updated = await admin.update(created.id, a_draft(client_key="pc", device_type="android"))

    assert updated.device_type == "android"


async def test_updating_onto_someone_elses_key_is_refused(
    admin: ClientAdminService, session: AsyncSession
) -> None:
    session.add(make_client("other", client_key="app"))
    await session.commit()
    created = await admin.create(a_draft(client_key="pc"))

    with pytest.raises(ClientKeyDuplicated):
        await admin.update(created.id, a_draft(client_key="app"))


async def test_updating_a_row_that_is_gone_is_refused(admin: ClientAdminService) -> None:
    with pytest.raises(ClientRecordNotFound):
        await admin.update(404, a_draft())


async def test_changing_the_status_locates_the_row_by_client_id(
    admin: ClientAdminService, session: AsyncSession
) -> None:
    session.add(make_client())
    await session.commit()

    view = await admin.change_status(PC_CLIENT_ID, Status.DISABLED)

    assert view.status == Status.DISABLED
    assert [row.status for row in await rows_of(session)] == [Status.DISABLED]


async def test_a_disabled_client_stops_letting_people_in(
    admin: ClientAdminService, service: ClientService, session: AsyncSession
) -> None:
    session.add(make_client())
    await session.commit()

    await admin.change_status(PC_CLIENT_ID, Status.DISABLED)

    with pytest.raises(ClientDisabled):
        await service.ensure_grant_allowed(PC_CLIENT_ID, "password")


async def test_changing_the_status_of_an_unknown_client_is_refused(
    admin: ClientAdminService,
) -> None:
    with pytest.raises(ClientRecordNotFound):
        await admin.change_status("nope", Status.DISABLED)


async def test_deleting_marks_the_rows_instead_of_dropping_them(
    admin: ClientAdminService, session: AsyncSession
) -> None:
    created = await admin.create(a_draft())

    await admin.delete([created.id])

    assert [row.del_flag for row in await rows_of(session)] == ["1"]


async def test_one_missing_id_stops_the_whole_batch(
    admin: ClientAdminService, session: AsyncSession
) -> None:
    created = await admin.create(a_draft())

    with pytest.raises(ClientRecordNotFound):
        await admin.delete([created.id, 404])

    assert [row.del_flag for row in await rows_of(session)] == ["0"]


async def test_a_deleted_client_can_no_longer_log_in(
    admin: ClientAdminService, service: ClientService
) -> None:
    created = await admin.create(a_draft())

    await admin.delete([created.id])

    assert created.client_id is not None
    with pytest.raises(ClientNotFound):
        await service.ensure_grant_allowed(created.client_id, "password")

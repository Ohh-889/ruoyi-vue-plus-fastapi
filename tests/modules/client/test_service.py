"""用例入口的测试，连内存 sqlite。

规则本体在 `Client` 上（见 test_models.py），这里验的是"取哪一行、按什么顺序调"。写那一路在
test_admin_service.py。
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow, SortDirection, SortItem
from app.modules.client.exceptions import (
    ClientDisabled,
    ClientNotFound,
    ClientRecordNotFound,
    GrantTypeNotAllowed,
)
from app.modules.client.listing import ClientCriteria
from app.modules.client.service import ClientService
from app.shared.enums import Status

from .conftest import PC_CLIENT_ID, make_client


async def test_a_normal_client_may_use_a_grant_type_it_opened(
    service: ClientService, session: AsyncSession
) -> None:
    session.add(make_client())
    await session.commit()

    await service.ensure_grant_allowed(PC_CLIENT_ID, "password")


async def test_an_unknown_client_is_rejected(service: ClientService) -> None:
    with pytest.raises(ClientNotFound):
        await service.ensure_grant_allowed("nope", "password")


async def test_a_soft_deleted_client_is_gone(service: ClientService, session: AsyncSession) -> None:
    client = make_client()
    session.add(client)
    await session.commit()
    client.mark_deleted()
    await session.commit()

    with pytest.raises(ClientNotFound):
        await service.ensure_grant_allowed(PC_CLIENT_ID, "password")


async def test_a_grant_type_the_client_did_not_open_is_rejected(
    service: ClientService, session: AsyncSession
) -> None:
    session.add(make_client(grant_type="password,social"))
    await session.commit()

    with pytest.raises(GrantTypeNotAllowed):
        await service.ensure_grant_allowed(PC_CLIENT_ID, "sms")


async def test_a_disabled_client_is_rejected(service: ClientService, session: AsyncSession) -> None:
    session.add(make_client(status=Status.DISABLED))
    await session.commit()

    with pytest.raises(ClientDisabled):
        await service.ensure_grant_allowed(PC_CLIENT_ID, "password")


async def test_the_client_id_column_is_what_gets_looked_up(
    service: ClientService, session: AsyncSession
) -> None:
    """查的是 client_id 列，不是主键 id。"""
    session.add(make_client("428a8310cd442757ae699df5d894f051"))
    await session.commit()

    with pytest.raises(ClientNotFound):
        await service.ensure_grant_allowed("1", "password")


async def a_row(session: AsyncSession, client_id: str, **overrides: object) -> None:
    session.add(make_client(client_id, **overrides))
    await session.commit()


async def test_the_list_leaves_out_deleted_rows(
    service: ClientService, session: AsyncSession
) -> None:
    deleted = make_client("gone", client_key="gone")
    deleted.mark_deleted()
    session.add(deleted)
    await a_row(session, PC_CLIENT_ID, client_key="pc")

    result = await service.list_clients(ClientCriteria(), PageWindow(1, 10))

    assert [view.client_key for view in result.records] == ["pc"]
    assert result.total == 1


async def test_the_list_filters_are_exact_matches(
    service: ClientService, session: AsyncSession
) -> None:
    """key 是等值匹配，半截 key 一条都不该命中（和 RuoYi 的 `eq` 一致）。"""
    await a_row(session, PC_CLIENT_ID, client_key="pc")
    await a_row(session, "other", client_key="app")

    exact = await service.list_clients(ClientCriteria(client_key="app"), PageWindow(1, 10))
    partial = await service.list_clients(ClientCriteria(client_key="ap"), PageWindow(1, 10))

    assert [view.client_key for view in exact.records] == ["app"]
    assert partial.records == []


async def test_the_list_can_filter_by_status(service: ClientService, session: AsyncSession) -> None:
    await a_row(session, PC_CLIENT_ID, client_key="pc")
    await a_row(session, "other", client_key="app", status=Status.DISABLED)

    result = await service.list_clients(ClientCriteria(status=Status.DISABLED), PageWindow(1, 10))

    assert [view.client_key for view in result.records] == ["app"]


async def test_the_list_sorts_by_primary_key_unless_asked_otherwise(
    service: ClientService, session: AsyncSession
) -> None:
    await a_row(session, PC_CLIENT_ID, client_key="pc")
    await a_row(session, "other", client_key="app")

    default = await service.list_clients(ClientCriteria(), PageWindow(1, 10))
    by_key = await service.list_clients(
        ClientCriteria(sort=(SortItem("clientKey", SortDirection.ASC),)), PageWindow(1, 10)
    )

    assert [view.client_key for view in default.records] == ["pc", "app"]
    assert [view.client_key for view in by_key.records] == ["app", "pc"]


async def test_the_view_splits_the_grant_types(
    service: ClientService, session: AsyncSession
) -> None:
    await a_row(session, PC_CLIENT_ID, grant_type="password,social")

    result = await service.list_clients(ClientCriteria(), PageWindow(1, 10))

    assert result.records[0].grant_types == ["password", "social"]


async def test_getting_a_row_that_is_not_there_is_refused(service: ClientService) -> None:
    with pytest.raises(ClientRecordNotFound):
        await service.get(404)


async def test_the_export_walks_every_page(service: ClientService, session: AsyncSession) -> None:
    await a_row(session, PC_CLIENT_ID, client_key="pc")
    await a_row(session, "other", client_key="app")

    pages = [page async for page in service.iter_export_pages(ClientCriteria(), size=1)]

    assert [[view.client_key for view in page] for page in pages] == [["pc"], ["app"]]


async def test_the_authorized_client_carries_the_session_timeouts(
    service: ClientService, session: AsyncSession
) -> None:
    """签发令牌的人要按这两列定时长，取不到就只能退回全局配置——那两列也就白配了。"""
    session.add(make_client(active_timeout=900, timeout=3600))
    await session.commit()

    client = await service.ensure_grant_allowed(PC_CLIENT_ID, "password")

    assert client.idle_timeout == timedelta(minutes=15)
    assert client.session_ttl == timedelta(hours=1)


async def test_a_client_that_never_expires_says_so_with_none(
    service: ClientService, session: AsyncSession
) -> None:
    """-1 要一路传成 None，中途变回 0 秒就是签出一批立刻失效的令牌。"""
    session.add(make_client(active_timeout=-1, timeout=-1))
    await session.commit()

    client = await service.ensure_grant_allowed(PC_CLIENT_ID, "password")

    assert client.idle_timeout is None
    assert client.session_ttl is None

"""用例入口的测试，连内存 sqlite。

规则本体在 `Client` 上（见 test_models.py），这里验的是"取哪一行、按什么顺序调"。
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.client.exceptions import ClientDisabled, ClientNotFound, GrantTypeNotAllowed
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

"""用例入口的测试，连内存 sqlite。

规则本体在 `Tenant` 上，这里验的是"取哪一行、按什么顺序调"。
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tenant.exceptions import (
    TenantAccountLimitReached,
    TenantDisabled,
    TenantExpired,
    TenantNotFound,
)
from app.modules.tenant.service import TenantService
from app.shared.enums import Status

from .conftest import days_ago, make_tenant


async def test_a_normal_tenant_accepts_a_new_user(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(make_tenant())
    await session.commit()

    await service.ensure_can_accept_new_user("000000", 3)


async def test_an_unknown_tenant_is_rejected(service: TenantService) -> None:
    with pytest.raises(TenantNotFound):
        await service.ensure_can_accept_new_user("999999", 0)


async def test_a_soft_deleted_tenant_is_gone_for_good(
    service: TenantService, session: AsyncSession
) -> None:
    """租户编号不许复用，删掉的那行也不能拿来收新用户。"""
    tenant = make_tenant()
    session.add(tenant)
    await session.commit()
    tenant.mark_deleted()
    await session.commit()

    with pytest.raises(TenantNotFound):
        await service.ensure_can_accept_new_user("000000", 0)


async def test_a_disabled_tenant_is_rejected(service: TenantService, session: AsyncSession) -> None:
    session.add(make_tenant(status=Status.DISABLED))
    await session.commit()

    with pytest.raises(TenantDisabled):
        await service.ensure_can_accept_new_user("000000", 0)


async def test_an_expired_tenant_is_rejected(service: TenantService, session: AsyncSession) -> None:
    session.add(make_tenant(expire_time=days_ago(1)))
    await session.commit()

    with pytest.raises(TenantExpired):
        await service.ensure_can_accept_new_user("000000", 0)


async def test_a_full_tenant_is_rejected(service: TenantService, session: AsyncSession) -> None:
    session.add(make_tenant(account_count=2))
    await session.commit()

    with pytest.raises(TenantAccountLimitReached):
        await service.ensure_can_accept_new_user("000000", 2)


async def test_an_unlimited_tenant_never_fills_up(
    service: TenantService, session: AsyncSession
) -> None:
    """account_count 是 -1，拿它直接比大小的话第一个用户就会被挡下。"""
    session.add(make_tenant())
    await session.commit()

    await service.ensure_can_accept_new_user("000000", 10_000)


async def test_being_disabled_wins_over_having_room(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(make_tenant(status=Status.DISABLED, account_count=100))
    await session.commit()

    with pytest.raises(TenantDisabled):
        await service.ensure_can_accept_new_user("000000", 0)


# --- 登录和续签走的那一道 -----------------------------------------------------


async def test_a_normal_tenant_is_usable(service: TenantService, session: AsyncSession) -> None:
    session.add(make_tenant())
    await session.commit()

    await service.ensure_usable("000000")


async def test_an_unknown_tenant_is_not_usable(service: TenantService) -> None:
    with pytest.raises(TenantNotFound):
        await service.ensure_usable("000009")


async def test_a_disabled_tenant_is_not_usable(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(make_tenant(status=Status.DISABLED))
    await session.commit()

    with pytest.raises(TenantDisabled):
        await service.ensure_usable("000000")


async def test_an_expired_tenant_is_not_usable(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(make_tenant(expire_time=days_ago(1)))
    await session.commit()

    with pytest.raises(TenantExpired):
        await service.ensure_usable("000000")

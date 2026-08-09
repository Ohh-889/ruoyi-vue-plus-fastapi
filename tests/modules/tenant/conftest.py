from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.tenant.constants import UNLIMITED_ACCOUNTS
from app.modules.tenant.models import Tenant
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.modules.tenant.service import TenantService


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """内存 sqlite 上的异步会话。

    StaticPool 让整个引擎只用一条连接，否则每条连接各拿一个空库，建完表的那条一还回去表
    就没了。
    """
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> TenantService:
    """默认开着多租户：关掉的话下拉框那几条用例还没查库就返回了。"""
    return TenantService(TenantRepository(session), TenantPackageRepository(session), enabled=True)


def make_tenant(
    tenant_id: str = DEFAULT_TENANT_ID,
    *,
    account_count: int = UNLIMITED_ACCOUNTS,
    **overrides: object,
) -> Tenant:
    """只填用例关心的列，其余留默认值。"""
    return Tenant(tenant_id=tenant_id, account_count=account_count, **overrides)


def days_ago(days: int) -> datetime:
    return datetime.now() - timedelta(days=days)

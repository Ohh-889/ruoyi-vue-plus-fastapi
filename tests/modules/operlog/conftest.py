from collections.abc import AsyncIterator
from datetime import datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.operlog.models import OperLog
from app.modules.operlog.repository import OperLogRepository
from app.modules.operlog.service import OperLogService

OPER_TIME = datetime(2026, 8, 5, 10, 30, 0)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> OperLogService:
    return OperLogService(session, OperLogRepository(session))


def a_log(
    oper_id: int,
    *,
    title: str = "用户管理",
    business_type: int = 1,
    oper_name: str = "admin",
    oper_ip: str = "10.0.0.9",
    status: int = 0,
    oper_time: datetime = OPER_TIME,
    cost_time: int = 12,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> OperLog:
    return OperLog(
        id=oper_id,
        tenant_id=tenant_id,
        title=title,
        business_type=business_type,
        oper_name=oper_name,
        oper_ip=oper_ip,
        status=status,
        oper_time=oper_time,
        cost_time=cost_time,
    )


async def store(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    await session.commit()

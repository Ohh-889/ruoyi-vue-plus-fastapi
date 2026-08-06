from collections.abc import AsyncIterator
from datetime import datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.logininfor.constants import LoginStatus
from app.modules.logininfor.models import LoginInfo
from app.modules.logininfor.repository import LoginInfoRepository
from app.modules.logininfor.service import LoginInfoService

LOGIN_TIME = datetime(2026, 8, 5, 10, 30, 0)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> LoginInfoService:
    return LoginInfoService(session, LoginInfoRepository(session))


def a_login(
    info_id: int,
    *,
    user_name: str = "admin",
    status: LoginStatus = LoginStatus.SUCCESS,
    ipaddr: str = "10.0.0.9",
    login_location: str = "内网IP",
    browser: str = "Chrome",
    os: str = "macOS",
    msg: str = "登录成功",
    login_time: datetime = LOGIN_TIME,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> LoginInfo:
    return LoginInfo(
        id=info_id,
        tenant_id=tenant_id,
        user_name=user_name,
        client_key="pc",
        device_type="pc",
        status=status,
        ipaddr=ipaddr,
        login_location=login_location,
        browser=browser,
        os=os,
        msg=msg,
        login_time=login_time,
    )


async def store(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    await session.commit()

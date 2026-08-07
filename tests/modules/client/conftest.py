from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.infra.db import Base
from app.modules.client.models import Client
from app.modules.client.repository import ClientRepository
from app.modules.client.service import ClientAdminService, ClientService
from app.shared.enums import Status

# 种子数据里的 PC 端
PC_CLIENT_ID = "e5cd7e4891bf95d1d19206ce24a7b32e"


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """内存 sqlite 上的异步会话。

    StaticPool 让整个引擎只用一条连接，否则每条连接各拿一个空库，建完表的那条一还回去表
    就没了。
    """
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    # 关掉 RETURNING，让 sqlite 的写入行为和 MySQL 一致：服务端默认值在 INSERT 之后不会跟着
    # 回来，用例要读就得自己回读。开着的话这一类问题在测试里全绿，一上 MySQL 就是
    # MissingGreenlet。
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> ClientService:
    return ClientService(ClientRepository(session))


@pytest.fixture
def admin(session: AsyncSession) -> ClientAdminService:
    return ClientAdminService(session, ClientRepository(session))


def make_client(
    client_id: str = PC_CLIENT_ID,
    *,
    grant_type: str | None = "password,social",
    status: str = Status.NORMAL,
    **overrides: object,
) -> Client:
    """只填用例关心的列，其余留默认值。

    status 要显式给：列上的 `default=` 是 INSERT 时才生效的，没落过库的对象拿到的是 None，
    看起来就像被停用了。
    """
    return Client(client_id=client_id, grant_type=grant_type, status=status, **overrides)

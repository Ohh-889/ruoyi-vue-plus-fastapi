from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.infra.db import Base
from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.user.models import User
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService


@pytest.fixture
def engine() -> Iterator[Engine]:
    """内存 sqlite。唯一约束和默认值都要真的走一遍 SQL 才算验证过。"""
    created = create_engine("sqlite://")
    Base.metadata.create_all(created)

    yield created

    created.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as opened:
        yield opened


@pytest.fixture
async def async_engine() -> AsyncIterator[AsyncEngine]:
    """仓储和用例跑在异步会话上，模型测试那两个 fixture 是同步的，不能共用。

    StaticPool 让整个引擎只用一条连接，否则每条连接各拿一个空库，建完表的那条一还回去表
    就没了。也正因为只有一条连接，另开一个会话读得到已提交的数据。
    """
    created = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with created.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield created

    await created.dispose()


@pytest.fixture
async def async_session(async_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(async_engine, expire_on_commit=False) as opened:
        yield opened


@pytest.fixture
def repository(async_session: AsyncSession) -> UserRepository:
    return UserRepository(async_session)


@pytest.fixture
def service(async_session: AsyncSession, repository: UserRepository) -> UserService:
    # 部门用真的，不用替身：`dept_name` 要不要跟着身份出来，只有连着库才验得出来
    return UserService(async_session, repository, DeptService(DeptRepository(async_session)))


def make_user(
    tenant_id: str = DEFAULT_TENANT_ID, username: str = "alice", **overrides: object
) -> User:
    """只填必填列，其余留默认值。用例关心哪一列就自己传哪一列。"""
    return User(tenant_id=tenant_id, username=username, **overrides)

from collections.abc import AsyncIterator, Iterator

import pytest
from fakeredis import FakeServer
from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dept.models import Dept
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptAdminService, DeptService
from app.modules.post.models import Post
from app.modules.post.occupancy import PostDeptOccupancy
from app.modules.post.repository import PostRepository
from app.modules.user.directory import UserDirectory
from app.modules.user.models import User
from app.modules.user.occupancy import UserDeptOccupancy
from app.modules.user.repository import UserRepository
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis


@pytest.fixture
def engine() -> Iterator[Engine]:
    created = create_engine("sqlite://")
    Base.metadata.create_all(created)

    yield created

    created.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as opened:
        yield opened


@pytest.fixture
async def async_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    # 关掉 RETURNING，让 sqlite 的写入行为和 MySQL 一致：服务端默认值（created_at）在
    # INSERT 之后不会跟着回来，用例得自己回读。开着的话这一整类问题在测试里全绿，一上
    # MySQL 就是 MissingGreenlet。
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
async def redis() -> AsyncIterator[FakePrefixedRedis]:
    """一个用例一台 fakeredis。部门写操作要清子树缓存，那一步得真的有个 redis 收。"""
    client = FakePrefixedRedis(server=FakeServer(), key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def service(async_session: AsyncSession) -> DeptService:
    """接的是真实的邻居：负责人的名字要去 sys_user 里查。"""
    return DeptService(DeptRepository(async_session), UserDirectory(UserRepository(async_session)))


@pytest.fixture
def admin(
    async_session: AsyncSession, service: DeptService, redis: FakePrefixedRedis
) -> DeptAdminService:
    """同上：删部门要去 sys_user 和 sys_post 里看有没有人和岗位。

    redis 用真的 fakeredis 而不是替身：写完要清部门子树缓存，那件事本身就是被测行为之一。
    """
    return DeptAdminService(
        async_session,
        DeptRepository(async_session),
        service,
        UserDeptOccupancy(UserRepository(async_session)),
        PostDeptOccupancy(PostRepository(async_session)),
        redis,
    )


def make_dept(
    dept_id: int, ancestors: str, *, parent_id: int = 0, name: str = "部门", **overrides: object
) -> Dept:
    """直接给定 ancestors，用来摆出各种树形。改结构的用例走 attach_to。"""
    return Dept(
        id=dept_id,
        tenant_id=DEFAULT_TENANT_ID,
        parent_id=parent_id,
        ancestors=ancestors,
        dept_name=name,
        **overrides,
    )


async def store(session: AsyncSession, *depts: Dept) -> None:
    session.add_all(depts)
    await session.commit()


async def a_user(session: AsyncSession, dept_id: int, *, user_id: int = 1) -> User:
    user = User(
        id=user_id,
        tenant_id=DEFAULT_TENANT_ID,
        dept_id=dept_id,
        username=f"user{user_id}",
        nickname=f"用户{user_id}",
        password="x",
    )
    session.add(user)
    await session.commit()
    return user


async def a_post(session: AsyncSession, dept_id: int, *, post_id: int = 1) -> Post:
    post = Post(
        id=post_id,
        tenant_id=DEFAULT_TENANT_ID,
        dept_id=dept_id,
        post_code=f"post{post_id}",
        post_name=f"岗位{post_id}",
        post_sort=post_id,
    )
    session.add(post)
    await session.commit()
    return post

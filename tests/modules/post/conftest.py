from collections.abc import AsyncIterator, Collection

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dept.models import Dept
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.post.models import Post
from app.modules.post.repository import PostRepository
from app.modules.post.service import PostService
from app.modules.user.directory import UserDirectory
from app.modules.user.models import User, UserPost
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from app.shared.enums import Status


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    # 关掉 RETURNING，让 sqlite 的写入行为和 MySQL 一致：服务端默认值（created_at）在 INSERT
    # 之后不会跟着回来，用例得自己回读。开着的话这一整类问题在测试里全绿，一上 MySQL 就是
    # MissingGreenlet。
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> PostService:
    """接的都是真实的邻居 service：查部门名、按归属部门筛、问岗位有没有人挂着都要跑到。"""
    depts = DeptService(DeptRepository(session), UserDirectory(UserRepository(session)))
    users = UserService(session, UserRepository(session), depts)
    return PostService(session, PostRepository(session), depts, users)


def a_post(
    post_id: int,
    *,
    dept_id: int = 100,
    code: str = "ceo",
    name: str = "董事长",
    category: str | None = None,
    sort: int = 1,
    status: Status = Status.NORMAL,
    remark: str | None = None,
) -> Post:
    return Post(
        id=post_id,
        tenant_id=DEFAULT_TENANT_ID,
        dept_id=dept_id,
        post_code=code,
        post_name=name,
        post_category=category,
        post_sort=sort,
        status=status,
        remark=remark,
    )


async def store(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    await session.commit()


async def a_dept(
    session: AsyncSession,
    dept_id: int,
    *,
    parent_id: int = 0,
    ancestors: str = "0",
    name: str = "部门",
) -> None:
    """直接给定 ancestors，用来摆出子部门筛选要的那棵树。"""
    session.add(
        Dept(
            id=dept_id,
            tenant_id=DEFAULT_TENANT_ID,
            parent_id=parent_id,
            ancestors=ancestors,
            dept_name=name,
        )
    )
    await session.commit()


async def assign_posts(session: AsyncSession, user_id: int, post_ids: Collection[int]) -> None:
    """把一个人挂到几个岗位上。用户行也要有，删岗位的判断查的是关联表。"""
    session.add(User(id=user_id, tenant_id=DEFAULT_TENANT_ID, username=f"u{user_id}"))
    session.add_all(UserPost(user_id=user_id, post_id=post_id) for post_id in post_ids)
    await session.commit()

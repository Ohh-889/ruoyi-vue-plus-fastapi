"""部门名的查询。登录时会调它填进会话，操作日志的 dept_name 从那里来。"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.infra.db import Base
from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.dept.models import Dept
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def service(session: AsyncSession) -> DeptService:
    return DeptService(DeptRepository(session))


async def a_dept(session: AsyncSession, name: str = "研发部") -> Dept:
    dept = Dept(tenant_id=DEFAULT_TENANT_ID, dept_name=name)
    session.add(dept)
    await session.commit()
    return dept


async def test_an_existing_dept_gives_its_name(service: DeptService, session: AsyncSession) -> None:
    dept = await a_dept(session)

    assert await service.name_of(dept.id) == "研发部"


async def test_no_dept_gives_an_empty_string(service: DeptService) -> None:
    """管理员建号时可以不选部门，dept_id 允许为空。"""
    assert await service.name_of(None) == ""


async def test_an_unknown_dept_gives_an_empty_string(service: DeptService) -> None:
    """不抛异常：调它的是登录流程，为一个只用来显示的名字让人登不进来不值当。"""
    assert await service.name_of(999) == ""


async def test_a_soft_deleted_dept_gives_an_empty_string(
    service: DeptService, session: AsyncSession
) -> None:
    dept = await a_dept(session)
    dept.mark_deleted()
    await session.commit()

    assert await service.name_of(dept.id) == ""

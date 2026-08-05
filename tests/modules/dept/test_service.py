"""部门名的查询。登录时会调它填进会话，操作日志的 dept_name 从那里来。"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dept.models import Dept
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService, DeptTreeCriteria
from app.shared.enums import Status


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


async def test_subtree_ids_include_the_department_and_all_descendants(
    service: DeptService, session: AsyncSession
) -> None:
    session.add_all(
        [
            Dept(id=100, tenant_id=DEFAULT_TENANT_ID, ancestors="0", dept_name="总部"),
            Dept(id=101, tenant_id=DEFAULT_TENANT_ID, ancestors="0,100", dept_name="研发"),
            Dept(id=102, tenant_id=DEFAULT_TENANT_ID, ancestors="0,100,101", dept_name="平台"),
            Dept(id=1000, tenant_id=DEFAULT_TENANT_ID, ancestors="0", dept_name="别的部门"),
        ]
    )
    await session.commit()

    assert await service.subtree_ids(100) == [100, 101, 102]


async def test_batch_names_skip_deleted_departments(
    service: DeptService, session: AsyncSession
) -> None:
    live = Dept(id=100, tenant_id=DEFAULT_TENANT_ID, ancestors="0", dept_name="研发")
    deleted = Dept(id=101, tenant_id=DEFAULT_TENANT_ID, ancestors="0", dept_name="旧部门")
    session.add_all([live, deleted])
    await session.commit()
    deleted.mark_deleted()
    await session.commit()

    assert await service.names_of({100, 101, 999}) == {100: "研发"}


async def test_department_tree_matches_ruoyi_node_shape_and_order(
    service: DeptService, session: AsyncSession
) -> None:
    session.add_all(
        [
            Dept(
                id=100,
                tenant_id=DEFAULT_TENANT_ID,
                parent_id=0,
                ancestors="0",
                dept_name="总部",
                order_num=0,
                status=Status.NORMAL,
            ),
            Dept(
                id=102,
                tenant_id=DEFAULT_TENANT_ID,
                parent_id=100,
                ancestors="0,100",
                dept_name="销售",
                order_num=2,
                status=Status.DISABLED,
            ),
            Dept(
                id=101,
                tenant_id=DEFAULT_TENANT_ID,
                parent_id=100,
                ancestors="0,100",
                dept_name="研发",
                order_num=1,
                status=Status.NORMAL,
            ),
        ]
    )
    await session.commit()

    roots = await service.tree(DeptTreeCriteria())

    assert [(node.id, node.label, node.disabled) for node in roots] == [(100, "总部", False)]
    assert [(node.id, node.label, node.disabled) for node in roots[0].children] == [
        (101, "研发", False),
        (102, "销售", True),
    ]


async def test_filtered_department_without_its_parent_becomes_a_tree_root(
    service: DeptService, session: AsyncSession
) -> None:
    session.add_all(
        [
            Dept(
                id=100,
                tenant_id=DEFAULT_TENANT_ID,
                parent_id=0,
                ancestors="0",
                dept_name="总部",
            ),
            Dept(
                id=101,
                tenant_id=DEFAULT_TENANT_ID,
                parent_id=100,
                ancestors="0,100",
                dept_name="平台研发",
            ),
        ]
    )
    await session.commit()

    roots = await service.tree(DeptTreeCriteria(dept_name="平台"))

    assert len(roots) == 1
    assert (roots[0].id, roots[0].parent_id, roots[0].label) == (101, 100, "平台研发")


async def test_belong_department_limits_the_tree_to_its_subtree(
    service: DeptService, session: AsyncSession
) -> None:
    session.add_all(
        [
            Dept(id=100, tenant_id=DEFAULT_TENANT_ID, ancestors="0", dept_name="总部"),
            Dept(
                id=101,
                tenant_id=DEFAULT_TENANT_ID,
                parent_id=100,
                ancestors="0,100",
                dept_name="研发",
            ),
            Dept(id=200, tenant_id=DEFAULT_TENANT_ID, ancestors="0", dept_name="分部"),
        ]
    )
    await session.commit()

    roots = await service.tree(DeptTreeCriteria(belong_dept_id=100))

    assert [node.id for node in roots] == [100]
    assert [node.id for node in roots[0].children] == [101]

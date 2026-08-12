"""岗位这一路的数据权限。

只过滤列表，没有单条的越权校验：RuoYi 给 `SysPostMapper` 标了 `@DataPermission`，但几个控制器
里没有 `checkPostDataScope`，这里跟着它。
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.data_scope import RoleScope, data_scope
from app.core.pagination import PageWindow
from app.modules.post.listing import PostCriteria
from app.modules.post.service import PostService
from tests.modules.post.conftest import a_post

MY_DEPT_ID = 101
THEIR_DEPT_ID = 102


@pytest.fixture(autouse=True)
async def posts(session: AsyncSession) -> None:
    session.add_all(
        [
            a_post(1, dept_id=MY_DEPT_ID, code="mine", name="我这边的"),
            a_post(2, dept_id=THEIR_DEPT_ID, code="theirs", name="别人那边的"),
        ]
    )
    await session.commit()


async def test_the_list_only_shows_the_posts_in_scope(service: PostService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)):
        page = await service.list_posts(PostCriteria(), PageWindow(current=1, size=10))

    assert [view.id for view in page.records] == [1]
    assert page.total == 1


async def test_nothing_is_filtered_without_a_scope(service: PostService) -> None:
    page = await service.list_posts(PostCriteria(), PageWindow(current=1, size=10))

    assert [view.id for view in page.records] == [1, 2]

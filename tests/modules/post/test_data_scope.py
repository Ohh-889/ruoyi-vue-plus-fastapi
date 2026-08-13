"""岗位这一路的数据权限：列表被过滤，按 id 改删被 `_ensure_visible` 拦。

RuoYi 给 `SysPostMapper` 标了 `@DataPermission`，但几个控制器里没有 `checkPostDataScope`，
按 id 改、删在那边够得着别人的岗位，这里没跟着它。回显用的那两条入口是刻意不过滤的，最后
一条钉着。
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.data_scope import RoleScope, data_scope
from app.core.pagination import PageWindow
from app.modules.post.exceptions import PostDataScopeDenied, PostNotFound
from app.modules.post.listing import PostCriteria
from app.modules.post.service import PostDraft, PostService
from tests.modules.post.conftest import a_post

MY_DEPT_ID = 101
THEIR_DEPT_ID = 102


def a_draft(*, dept_id: int, code: str = "mine", name: str = "我这边的") -> PostDraft:
    return PostDraft(dept_id=dept_id, post_code=code, post_name=name, post_sort=1)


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


async def test_the_detail_of_a_post_in_scope_is_returned(service: PostService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)):
        view = await service.get(1)

    assert view.id == 1


async def test_the_detail_of_a_post_out_of_scope_is_rejected(service: PostService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(PostDataScopeDenied):
        await service.get(2)


async def test_the_detail_of_an_unknown_post_is_still_a_404(service: PostService) -> None:
    """先查存在性再校验范围，否则打错一个 id 会报成没权限。"""
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(PostNotFound):
        await service.get(999)


async def test_editing_a_post_out_of_scope_is_rejected(service: PostService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(PostDataScopeDenied):
        await service.update(2, a_draft(dept_id=THEIR_DEPT_ID, code="theirs", name="改个名"))


async def test_deleting_a_post_out_of_scope_is_rejected(service: PostService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(PostDataScopeDenied):
        await service.delete([1, 2])


async def test_a_post_cannot_be_moved_into_an_invisible_department(service: PostService) -> None:
    """改归属也要判，否则能把自己的岗位塞进一个自己看不见的部门。"""
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(PostDataScopeDenied):
        await service.update(1, a_draft(dept_id=THEIR_DEPT_ID))


async def test_a_post_cannot_be_created_in_an_invisible_department(service: PostService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(PostDataScopeDenied):
        await service.create(a_draft(dept_id=THEIR_DEPT_ID, code="new", name="新岗位"))


async def test_a_post_in_ones_own_department_can_be_created(service: PostService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)):
        view = await service.create(a_draft(dept_id=MY_DEPT_ID, code="new", name="新岗位"))

    assert view.dept_id == MY_DEPT_ID


async def test_a_post_out_of_scope_cannot_be_assigned_to_a_user(service: PostService) -> None:
    """user 模块给人挂岗位前问这条，对应 RuoYi `insertUserPost` 里的 selectPostCount 校验。"""
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(PostDataScopeDenied):
        await service.ensure_assignable([1, 2])


async def test_a_post_in_scope_can_be_assigned_to_a_user(service: PostService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)):
        await service.ensure_assignable([1])


async def test_the_echo_entry_points_are_not_filtered(service: PostService) -> None:
    """回显某个人身上挂着什么，不过数据权限：凭空少一个岗位比看见别的部门的岗位名更糟。"""
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)):
        views = await service.views_of([1, 2])
        existing = await service.existing_ids([1, 2])

    assert [view.id for view in views] == [1, 2]
    assert existing == {1, 2}

"""岗位的查询、增删改，以及它和部门、用户之间那几步。"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow, SortDirection, SortItem
from app.modules.post.exceptions import (
    PostAssignedToUser,
    PostCodeDuplicated,
    PostDisableRejected,
    PostNameDuplicated,
    PostNotFound,
)
from app.modules.post.listing import PostCriteria
from app.modules.post.models import Post
from app.modules.post.service import PostDraft, PostService
from app.shared.enums import Status
from tests.modules.post.conftest import a_dept, a_post, assign_posts, store

FIRST_PAGE = PageWindow(current=1, size=10)


def a_draft(**overrides: object) -> PostDraft:
    fields: dict[str, object] = {
        "dept_id": 100,
        "post_code": "ceo",
        "post_name": "董事长",
        "post_sort": 1,
    }
    fields.update(overrides)
    return PostDraft(**fields)  # type: ignore[arg-type]


async def test_the_list_filters_on_every_condition(
    service: PostService, session: AsyncSession
) -> None:
    await store(
        session,
        a_post(1, code="ceo", name="董事长", category="A", sort=1),
        a_post(2, code="se", name="项目经理", category="B", sort=2),
        a_post(3, code="hr", name="人事经理", category="B", sort=3, status=Status.DISABLED),
    )

    assert [post.id for post in (await service.list_posts(PostCriteria(), FIRST_PAGE)).records] == [
        1,
        2,
        3,
    ]
    by_name = await service.list_posts(PostCriteria(post_name="经理"), FIRST_PAGE)
    assert [post.id for post in by_name.records] == [2, 3]
    by_code = await service.list_posts(PostCriteria(post_code="e"), FIRST_PAGE)
    assert [post.id for post in by_code.records] == [1, 2]
    by_category = await service.list_posts(PostCriteria(post_category="B"), FIRST_PAGE)
    assert [post.id for post in by_category.records] == [2, 3]
    disabled = await service.list_posts(PostCriteria(status=Status.DISABLED), FIRST_PAGE)
    assert [post.id for post in disabled.records] == [3]


async def test_the_list_counts_every_match_but_returns_one_page(
    service: PostService, session: AsyncSession
) -> None:
    await store(
        session, *(a_post(index, code=f"p{index}", name=f"岗位{index}") for index in range(1, 6))
    )

    page = await service.list_posts(PostCriteria(), PageWindow(current=2, size=2))

    assert page.total == 5
    assert [post.id for post in page.records] == [3, 4]


async def test_the_list_sorts_on_the_column_the_front_end_asks_for(
    service: PostService, session: AsyncSession
) -> None:
    await store(
        session,
        a_post(1, code="ceo", name="董事长", sort=3),
        a_post(2, code="se", name="项目经理", sort=1),
    )

    criteria = PostCriteria(sort=(SortItem(field="postCode", direction=SortDirection.DESC),))
    page = await service.list_posts(criteria, FIRST_PAGE)

    # 默认是按 post_sort 升序（2 在前），指定排序之后按编码倒序
    assert [post.id for post in page.records] == [2, 1]


async def test_a_single_department_filter_ignores_the_subtree(
    service: PostService, session: AsyncSession
) -> None:
    await a_dept(session, 100, ancestors="0")
    await a_dept(session, 101, parent_id=100, ancestors="0,100")
    await store(session, a_post(1, dept_id=100, code="ceo"), a_post(2, dept_id=101, code="se"))

    only = await service.list_posts(PostCriteria(dept_id=100), FIRST_PAGE)
    subtree = await service.list_posts(PostCriteria(belong_dept_id=100), FIRST_PAGE)
    both = await service.list_posts(PostCriteria(dept_id=100, belong_dept_id=101), FIRST_PAGE)

    assert [post.id for post in only.records] == [1]
    assert [post.id for post in subtree.records] == [1, 2]
    # 两个都给时以 deptId 为准
    assert [post.id for post in both.records] == [1]


async def test_a_belonging_department_that_is_gone_matches_nothing(
    service: PostService, session: AsyncSession
) -> None:
    """回全量会让操作者以为筛选没生效。"""
    await store(session, a_post(1, dept_id=100))

    page = await service.list_posts(PostCriteria(belong_dept_id=404), FIRST_PAGE)

    assert page.records == []
    assert page.total == 0


async def test_the_list_carries_the_department_name(
    service: PostService, session: AsyncSession
) -> None:
    await a_dept(session, 100, name="研发部")
    await store(session, a_post(1, dept_id=100), a_post(2, dept_id=999, code="se"))

    page = await service.list_posts(PostCriteria(), FIRST_PAGE)

    assert [(post.id, post.dept_name) for post in page.records] == [(1, "研发部"), (2, "")]


async def test_an_unknown_post_cannot_be_read(service: PostService) -> None:
    with pytest.raises(PostNotFound):
        await service.get(404)


async def test_the_dropdown_by_department_keeps_the_disabled_ones(
    service: PostService, session: AsyncSession
) -> None:
    """岗位管理页在用，看得见才知道某个岗位为什么选不了。"""
    await store(
        session,
        a_post(1, dept_id=100, code="ceo"),
        a_post(2, dept_id=100, code="hr", status=Status.DISABLED),
        a_post(3, dept_id=101, code="se"),
    )

    options = await service.options(dept_id=100, post_ids=())

    assert [post.id for post in options] == [1, 2]


async def test_the_dropdown_by_id_leaves_the_disabled_ones_out(
    service: PostService, session: AsyncSession
) -> None:
    """用户表单回显，停用的岗位不该再出现在可选项里。"""
    await store(session, a_post(1, code="ceo"), a_post(2, code="hr", status=Status.DISABLED))

    options = await service.options(dept_id=None, post_ids=(1, 2))

    assert [post.id for post in options] == [1]


async def test_the_dropdown_without_any_filter_is_empty(service: PostService) -> None:
    assert await service.options(dept_id=None, post_ids=()) == []


async def test_a_created_post_comes_back_with_its_id_and_timestamp(
    service: PostService, session: AsyncSession
) -> None:
    await a_dept(session, 100, name="研发部")

    view = await service.create(a_draft())

    assert view.id > 0
    # created_at 是数据库填的，写完要回读一次才有
    assert view.created_at is not None
    assert view.dept_name == "研发部"
    assert (await session.scalar(select(Post.post_code))) == "ceo"


async def test_two_posts_in_one_department_cannot_share_a_name(
    service: PostService, session: AsyncSession
) -> None:
    await store(session, a_post(1, dept_id=100, name="董事长", code="ceo"))

    with pytest.raises(PostNameDuplicated):
        await service.create(a_draft(post_name="董事长", post_code="other"))


async def test_the_same_name_in_another_department_is_fine(
    service: PostService, session: AsyncSession
) -> None:
    await store(session, a_post(1, dept_id=100, name="经理", code="m1"))

    view = await service.create(a_draft(dept_id=101, post_name="经理", post_code="m2"))

    assert view.id > 0


async def test_a_post_code_is_unique_across_departments(
    service: PostService, session: AsyncSession
) -> None:
    """编码是岗位在导入数据和对接接口里的标识，跨部门重复了没人分得清。"""
    await store(session, a_post(1, dept_id=100, code="ceo", name="董事长"))

    with pytest.raises(PostCodeDuplicated):
        await service.create(a_draft(dept_id=101, post_code="ceo", post_name="总经理"))


async def test_an_edited_post_may_keep_its_own_name_and_code(
    service: PostService, session: AsyncSession
) -> None:
    await store(session, a_post(1, dept_id=100, code="ceo", name="董事长"))

    view = await service.update(1, a_draft(post_sort=9, remark="改了排序"))

    assert view.post_sort == 9
    assert view.remark == "改了排序"


async def test_an_edited_post_still_cannot_take_a_used_code(
    service: PostService, session: AsyncSession
) -> None:
    await store(session, a_post(1, code="ceo", name="董事长"), a_post(2, code="se", name="经理"))

    with pytest.raises(PostCodeDuplicated):
        await service.update(2, a_draft(post_code="ceo", post_name="经理"))


async def test_an_unknown_post_cannot_be_edited(service: PostService) -> None:
    with pytest.raises(PostNotFound):
        await service.update(404, a_draft())


async def test_a_post_with_people_on_it_cannot_be_disabled(
    service: PostService, session: AsyncSession
) -> None:
    await store(session, a_post(1, code="ceo", name="董事长"))
    await assign_posts(session, 7, [1])

    with pytest.raises(PostDisableRejected):
        await service.update(1, a_draft(status=Status.DISABLED))

    assert (await session.scalar(select(Post.status))) == Status.NORMAL


async def test_a_post_nobody_holds_can_be_disabled(
    service: PostService, session: AsyncSession
) -> None:
    await store(session, a_post(1, code="ceo", name="董事长"))
    await assign_posts(session, 7, [2])

    view = await service.update(1, a_draft(status=Status.DISABLED))

    assert view.status == Status.DISABLED


async def test_a_post_with_people_on_it_cannot_be_deleted(
    service: PostService, session: AsyncSession
) -> None:
    await store(session, a_post(1, code="ceo", name="董事长"), a_post(2, code="se", name="经理"))
    await assign_posts(session, 7, [2])

    with pytest.raises(PostAssignedToUser):
        await service.delete([1, 2])

    # 一条过不了整批都不删，1 号也还在
    assert len((await session.scalars(select(Post))).all()) == 2


async def test_deleting_a_post_that_is_already_gone_is_refused(
    service: PostService, session: AsyncSession
) -> None:
    """静默成功会让操作者以为自己删掉了别的东西。"""
    await store(session, a_post(1, code="ceo"))

    with pytest.raises(PostNotFound):
        await service.delete([1, 404])

    assert len((await session.scalars(select(Post))).all()) == 1


async def test_free_posts_are_deleted_for_real(service: PostService, session: AsyncSession) -> None:
    await store(session, a_post(1, code="ceo"), a_post(2, code="se"))

    await service.delete([1, 2])

    assert (await session.scalars(select(Post))).all() == []


# --- 导出分页 -----------------------------------------------------------------


async def test_export_hands_over_every_page(service: PostService, session: AsyncSession) -> None:
    for post_id in range(1, 6):
        await store(session, a_post(post_id, code=f"p{post_id}", name=f"岗位{post_id}"))

    pages = [page async for page in service.iter_export_pages(PostCriteria(), size=2)]

    assert [len(page) for page in pages] == [2, 2, 1]


async def test_export_stops_instead_of_asking_for_a_page_past_the_end(
    service: PostService, session: AsyncSession
) -> None:
    for post_id in range(1, 5):
        await store(session, a_post(post_id, code=f"p{post_id}", name=f"岗位{post_id}"))

    pages = [page async for page in service.iter_export_pages(PostCriteria(), size=2)]

    assert [view.id for page in pages for view in page] == [1, 2, 3, 4]


async def test_exporting_an_empty_result_yields_nothing(service: PostService) -> None:
    pages = [page async for page in service.iter_export_pages(PostCriteria(), size=2)]

    assert pages == []


async def test_export_carries_the_filters_through(
    service: PostService, session: AsyncSession
) -> None:
    await store(session, a_post(1, code="ceo", name="董事长"), a_post(2, code="se", name="经理"))

    pages = [
        page async for page in service.iter_export_pages(PostCriteria(post_name="经理"), size=2)
    ]

    assert [view.post_name for page in pages for view in page] == ["经理"]


async def test_export_fills_in_the_department_name(
    service: PostService, session: AsyncSession
) -> None:
    """导出走的是同一个用例，部门名照样查得到。"""
    await a_dept(session, 100, name="研发部")
    await store(session, a_post(1, dept_id=100))

    pages = [page async for page in service.iter_export_pages(PostCriteria(), size=2)]

    assert [view.dept_name for page in pages for view in page] == ["研发部"]

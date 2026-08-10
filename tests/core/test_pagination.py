from collections.abc import Awaitable, Callable

import pytest
from pydantic import BaseModel, ValidationError

from app.core.pagination import (
    Page,
    PageQuery,
    PageResult,
    PageWindow,
    RuoYiBaseQuery,
    RuoYiPageQuery,
    SortablePageQuery,
    SortDirection,
    SortItem,
    SortQuery,
    iter_pages,
)


class Item(BaseModel):
    name: str


def paged(total: int) -> Callable[[PageWindow], Awaitable[PageResult[int]]]:
    """把 0..total-1 当成一张表，按窗口切一页出来。"""
    rows = list(range(total))

    async def fetch(window: PageWindow) -> PageResult[int]:
        return PageResult(records=rows[window.offset : window.offset + window.size], total=total)

    return fetch


def test_page_copies_the_window_from_the_query() -> None:
    query = PageQuery(current=3, size=20)

    page = Page.of([Item(name="书")], total=41, query=query)

    assert (page.current, page.size, page.total) == (3, 20, 41)


def test_offset_is_zero_based_for_the_first_page() -> None:
    assert PageQuery(current=1, size=10).offset == 0
    assert PageQuery(current=3, size=10).offset == 20


def test_the_page_shape_matches_the_frontend_contract() -> None:
    """skyroc-admin 的表格按这四个字段取数，改名字就是一次全站故障。"""
    page = Page.of([Item(name="书")], total=1, query=PageQuery())

    assert set(page.model_dump().keys()) == {"records", "total", "current", "size"}


def test_an_oversized_page_is_rejected() -> None:
    """没有上限时一个 size=1000000 就能把数据库和内存一起拖垮。"""
    with pytest.raises(ValidationError):
        PageQuery(size=101)


@pytest.mark.parametrize("current", [0, -1])
def test_page_numbers_start_at_one(current: int) -> None:
    with pytest.raises(ValidationError):
        PageQuery(current=current)


def test_defaults_are_usable_without_any_query_string() -> None:
    query = PageQuery()

    assert (query.current, query.size, query.offset) == (1, 10, 0)


def test_query_converts_to_an_internal_window() -> None:
    window = PageQuery(current=3, size=20).to_window()

    assert window == PageWindow(current=3, size=20)
    assert window.offset == 40


@pytest.mark.parametrize(("current", "size"), [(0, 10), (1, 0)])
def test_internal_windows_reject_non_positive_values(current: int, size: int) -> None:
    with pytest.raises(ValueError):
        PageWindow(current=current, size=size)


def test_page_result_maps_records_without_changing_the_total() -> None:
    result = PageResult(records=[1, 2], total=7)

    mapped = result.map(lambda value: str(value))

    assert mapped == PageResult(records=["1", "2"], total=7)


def test_page_builds_from_an_internal_result() -> None:
    query = PageQuery(current=2, size=5)

    page = Page.from_result(PageResult(records=[Item(name="书")], total=8), query=query)

    assert (page.current, page.size, page.total) == (2, 5, 8)


def test_one_sort_direction_applies_to_every_field() -> None:
    query = SortablePageQuery(orderByColumn="userName,createTime", isAsc="desc")

    assert query.to_sort() == (
        SortItem(field="userName", direction=SortDirection.DESC),
        SortItem(field="createTime", direction=SortDirection.DESC),
    )


def test_frontend_sort_direction_names_are_accepted() -> None:
    query = SortablePageQuery(
        orderByColumn="userName,createTime",
        isAsc="ascending,descending",
    )

    assert [item.direction for item in query.to_sort()] == [
        SortDirection.ASC,
        SortDirection.DESC,
    ]


def test_sorting_alone_carries_no_paging_fields() -> None:
    """导出接口收的就是它：要排序，不要 current/size。"""
    assert set(SortQuery.model_fields) == {"order_by_column", "is_asc"}


def test_the_sortable_page_query_still_carries_both() -> None:
    query = SortablePageQuery(orderByColumn="userName", isAsc="asc", current=2, size=5)

    assert query.to_window() == PageWindow(current=2, size=5)
    assert query.to_sort() == (SortItem(field="userName", direction=SortDirection.ASC),)


def test_ruoyi_page_names_are_normalized_to_the_shared_window() -> None:
    query = RuoYiPageQuery(pageNum=3, pageSize=20)

    assert (query.current, query.size, query.offset) == (3, 20, 40)


def test_ruoyi_base_entity_date_params_are_supported() -> None:
    query = RuoYiBaseQuery(
        **{
            "params[beginTime]": "2026-08-01T00:00:00Z",
            "params[endTime]": "2026-08-31T23:59:59Z",
        }
    )

    assert query.range_begin is not None
    assert query.range_end is not None


def test_conflicting_native_and_ruoyi_page_names_are_rejected() -> None:
    with pytest.raises(ValidationError, match="current 和 pageNum 不能冲突"):
        RuoYiPageQuery(current=2, pageNum=3)


def test_a_reversed_time_range_is_rejected() -> None:
    with pytest.raises(ValidationError, match="开始时间不能晚于结束时间"):
        RuoYiBaseQuery(beginTime="2026-08-31T00:00:00Z", endTime="2026-08-01T00:00:00Z")


def test_a_reversed_ruoyi_time_range_is_rejected() -> None:
    with pytest.raises(ValidationError, match="开始时间不能晚于结束时间"):
        RuoYiBaseQuery(
            **{
                "params[beginTime]": "2026-08-31T00:00:00Z",
                "params[endTime]": "2026-08-01T00:00:00Z",
            }
        )


def test_sort_fields_outside_the_whitelist_are_rejected() -> None:
    query = SortablePageQuery(orderByColumn="userName,password", isAsc="asc")

    with pytest.raises(ValueError, match="不支持按 password 排序"):
        query.check_sort_fields({"userName", "createTime"})


def test_whitelisted_sort_fields_pass() -> None:
    query = SortablePageQuery(orderByColumn="userName", isAsc="asc")

    query.check_sort_fields({"userName", "createTime"})


@pytest.mark.parametrize(
    ("order_by", "direction"),
    [
        ("userName", None),
        (None, "asc"),
        ("userName,createTime", "asc,desc,asc"),
        ("userName", "sideways"),
        ("userName desc", "asc"),
    ],
)
def test_invalid_sort_protocol_is_rejected(order_by: str | None, direction: str | None) -> None:
    with pytest.raises(ValidationError):
        SortablePageQuery(orderByColumn=order_by, isAsc=direction)


# --- 逐页遍历 ---


async def test_iter_pages_walks_every_row_exactly_once() -> None:
    pages = [page async for page in iter_pages(paged(7), size=3)]

    assert pages == [[0, 1, 2], [3, 4, 5], [6]]


async def test_iter_pages_stops_at_the_total_without_one_more_query() -> None:
    """最后一页正好填满时不再多打一次查询。导出走的是同一条 SQL，多打一次就是白扫一遍表。"""
    calls = 0
    fetch = paged(6)

    async def counted(window: PageWindow) -> PageResult[int]:
        nonlocal calls
        calls += 1
        return await fetch(window)

    pages = [page async for page in iter_pages(counted, size=3)]

    assert pages == [[0, 1, 2], [3, 4, 5]]
    assert calls == 2


async def test_iter_pages_on_an_empty_table_yields_nothing() -> None:
    assert [page async for page in iter_pages(paged(0), size=3)] == []

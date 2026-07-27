import pytest
from pydantic import BaseModel, ValidationError

from app.core.pagination import Page, PageQuery


class Item(BaseModel):
    name: str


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

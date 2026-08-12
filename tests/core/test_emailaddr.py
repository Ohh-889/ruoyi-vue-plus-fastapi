import pytest

from app.core.emailaddr import normalize_email


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Alice@Example.COM", "alice@example.com"),
        ("  alice@example.com  ", "alice@example.com"),
        ("\tAlice@Example.com\n", "alice@example.com"),
        ("alice@example.com", "alice@example.com"),
    ],
)
def test_an_address_comes_out_trimmed_and_lowercased(raw: str, expected: str) -> None:
    assert normalize_email(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_a_blank_address_counts_as_not_filled_in(raw: str) -> None:
    """空串不能落库：邮箱上有唯一索引，两个人都没填的话第二行就插不进去。"""
    assert normalize_email(raw) is None


def test_normalizing_twice_changes_nothing() -> None:
    """写库走一遍、查库走一遍，两遍结果必须一样，否则查不到自己刚写的行。"""
    once = normalize_email(" Alice@Example.COM ")

    assert normalize_email(once) == once


@pytest.mark.parametrize("raw", [None, 42, ["alice@example.com"]])
def test_anything_that_is_not_a_string_passes_through(raw: object) -> None:
    """类型错由校验器报，在这里转成别的东西会把错误信息换成一条看不懂的。"""
    assert normalize_email(raw) is raw

import json

from app.core.operlog.payload import (
    MASK,
    MAX_DEPTH,
    SKIPPED,
    _parse_body,
    scrub,
    truncate,
)


def test_scrub_masks_sensitive_keys_by_substring() -> None:
    result = scrub({"username": "ohh", "password": "p", "accessToken": "t", "age": 30})

    assert result == {"username": "ohh", "password": MASK, "accessToken": MASK, "age": 30}


def test_scrub_walks_into_nested_structures() -> None:
    result = scrub({"users": [{"name": "a", "pwd": "x"}, {"name": "b", "pwd": "y"}]})

    assert result == {"users": [{"name": "a", "pwd": MASK}, {"name": "b", "pwd": MASK}]}


def test_scrub_honours_extra_exclusions() -> None:
    result = scrub({"nickname": "n", "email": "e"}, frozenset({"nickname"}))

    assert result == {"nickname": MASK, "email": "e"}


def test_scrub_stops_at_max_depth() -> None:
    deep: dict = {"v": 1}
    for _ in range(MAX_DEPTH + 2):
        deep = {"child": deep}

    dumped = json.dumps(scrub(deep), ensure_ascii=False)

    assert "嵌套过深" in dumped


def test_truncate_keeps_short_text_untouched() -> None:
    assert truncate("abc", 10) == "abc"


def test_truncate_marks_the_original_length() -> None:
    result = truncate("x" * 50, 10)

    assert result.startswith("x" * 10)
    assert "共 50 字符" in result


def test_parse_body_reads_json() -> None:
    assert _parse_body(b'{"a": 1}', "application/json") == {"a": 1}


def test_parse_body_flattens_single_valued_form_fields() -> None:
    parsed = _parse_body(b"username=ohh&tag=a&tag=b", "application/x-www-form-urlencoded")

    assert parsed == {"username": "ohh", "tag": ["a", "b"]}


def test_parse_body_skips_unparseable_content() -> None:
    # 认不出结构就没法按 key 脱敏，宁可不记也不能原样落库
    assert _parse_body(b"\x00\x01rubbish", "application/octet-stream") == SKIPPED


def test_parse_body_returns_none_for_empty_body() -> None:
    assert _parse_body(b"", "application/json") is None

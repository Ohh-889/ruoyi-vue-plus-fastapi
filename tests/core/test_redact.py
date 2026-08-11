import json

from app.core.redact import MASK, MAX_DEPTH, is_sensitive, scrub


def test_a_field_is_sensitive_when_the_name_contains_a_blacklisted_word() -> None:
    assert is_sensitive("oldPassword")
    assert is_sensitive("X-Access-Token")
    assert not is_sensitive("username")


def test_extra_exclusions_match_the_whole_name() -> None:
    """业务敏感字段按全名，不按子串：exclude 里放 "name" 不该把 nickname 一起盖掉。"""
    assert is_sensitive("id_card", frozenset({"id_card"}))
    assert not is_sensitive("id_card_no", frozenset({"id_card"}))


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

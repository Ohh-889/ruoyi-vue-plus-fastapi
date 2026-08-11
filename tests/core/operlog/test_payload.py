import json

from starlette.responses import Response

from app.core.operlog.payload import SKIPPED, _parse_body, build_response_result, truncate
from app.core.operlog.types import LogMeta
from app.core.redact import MASK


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


def test_response_result_records_a_masked_json_body() -> None:
    response = Response(
        content=json.dumps({"username": "ohh", "token": "t"}), media_type="application/json"
    )

    result = build_response_result(response, LogMeta("用户管理"))

    assert json.loads(result or "") == {"username": "ohh", "token": MASK}

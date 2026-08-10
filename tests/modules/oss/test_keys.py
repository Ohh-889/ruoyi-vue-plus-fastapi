"""对象 key 拼成什么样。key 写进库之后就不能变了，所以这几条是契约不是实现细节。"""

from __future__ import annotations

import re

from app.core.tenant import tenant_scope
from app.modules.oss.keys import build_object_key, file_suffix


def test_the_suffix_comes_from_the_last_dot() -> None:
    assert file_suffix("头像.PNG") == ".PNG"


def test_a_name_without_a_dot_has_no_suffix() -> None:
    assert file_suffix("README") == ""


def test_a_non_ascii_tail_after_the_last_dot_is_not_a_suffix() -> None:
    """`报告.2026.最终版` 的最后一段不是扩展名，当成后缀会拼出 `.最终版` 这种 key。"""
    assert file_suffix("报告.2026.最终版") == ""


def test_the_key_carries_the_prefix_tenant_date_and_suffix() -> None:
    with tenant_scope("000123"):
        key = build_object_key(prefix="image", suffix=".png")

    assert re.fullmatch(r"image/000123/\d{4}/\d{2}/\d{2}/[0-9a-f]{32}\.png", key)


def test_an_empty_prefix_leaves_no_leading_slash() -> None:
    """开头多一个斜杠会在桶里造出一个空名字的目录。"""
    with tenant_scope("000000"):
        key = build_object_key(prefix="", suffix="")

    assert not key.startswith("/")
    assert key.startswith("000000/")


def test_two_uploads_never_share_a_key() -> None:
    with tenant_scope("000000"):
        first = build_object_key(prefix="", suffix=".png")
        second = build_object_key(prefix="", suffix=".png")

    assert first != second

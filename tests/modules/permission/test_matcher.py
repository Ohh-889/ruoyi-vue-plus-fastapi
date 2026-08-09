"""匹配规则。语义要和 sa-token 的 vagueMatch 一致，判错的表现是按钮灰着但接口调得通。"""

from __future__ import annotations

import pytest

from app.modules.permission.matcher import Mode, has, matches, satisfies

ALL = "*:*:*"


def test_an_exact_code_matches_itself() -> None:
    assert matches("system:user:list", "system:user:list")


def test_a_different_code_does_not_match() -> None:
    assert not matches("system:user:list", "system:user:edit")


def test_the_super_admin_wildcard_covers_everything() -> None:
    assert matches(ALL, "system:user:list")
    assert matches(ALL, "monitor:online:forceLogout")


def test_a_wildcard_spans_more_segments_than_it_has() -> None:
    """`system:*` 覆盖 `system:user:list`，两者段数不同。

    这一条是分段实现会漏掉的：sa-token 的 `*` 通配的是任意长度的字符，不是一个冒号分段。
    漏判的表现是持有通配授权的租户管理员满屏按钮都是灰的，而它只在配了通配的部署上复现。
    """
    assert matches("system:*", "system:user:list")


def test_a_wildcard_does_not_cross_into_another_prefix() -> None:
    assert not matches("system:user:*", "system:role:list")


def test_a_dot_in_the_pattern_is_not_a_regex_wildcard() -> None:
    """标识里的 `.` 得当字面量。对整串做 replace 的写法会让 `a.b:*` 匹配上 `axb:read`。"""
    assert not matches("a.b:*", "axb:read")
    assert matches("a.b:*", "a.b:read")


def test_an_empty_permission_set_grants_nothing() -> None:
    assert not has([], "system:user:list")


def test_a_holder_needs_only_one_covering_code() -> None:
    assert has(["system:role:list", "system:user:*"], "system:user:edit")


@pytest.mark.parametrize(
    ("owned", "required", "mode", "expected"),
    [
        (["a:b:c", "a:b:d"], ["a:b:c", "a:b:d"], Mode.AND, True),
        (["a:b:c"], ["a:b:c", "a:b:d"], Mode.AND, False),
        (["a:b:c"], ["a:b:c", "a:b:d"], Mode.OR, True),
        ([], ["a:b:c"], Mode.OR, False),
    ],
)
def test_and_requires_all_while_or_requires_one(
    owned: list[str], required: list[str], mode: Mode, expected: bool
) -> None:
    assert satisfies(owned, required, mode=mode) is expected


def test_no_requirement_lets_everyone_through() -> None:
    """没声明就是不限。挂了空的 require_perm 应该等于没挂，而不是谁都进不去。"""
    assert satisfies([], [])

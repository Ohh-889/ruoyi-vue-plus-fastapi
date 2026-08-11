"""脱敏判定函数的语义。

两处和 `require_perm` 不一样，都是故意的，所以每条都单独钉住：空 perms 判成"只有管理员
能看"，管理员按身份特判。改这两条之前先读 `_sensitive_guard` 的 docstring。
"""

from collections.abc import Iterator

import pytest

from app.config import get_settings
from app.modules.auth.dependencies import _sensitive_guard
from app.modules.role.constants import SUPER_ADMIN_ROLE_KEY, TENANT_ADMIN_ROLE_KEY
from tests.conftest import a_session

EDIT = "system:user:edit"


@pytest.fixture(autouse=True)
def _reset_settings() -> Iterator[None]:
    yield
    get_settings.cache_clear()


def test_a_field_without_perms_is_hidden_from_everyone_but_the_admins() -> None:
    """`satisfies` 对空要求返回放行，直接透传过去的话不声明豁免的字段反而人人可见。"""
    guard = _sensitive_guard(a_session(permissions=[EDIT], roles=[]))

    assert not guard(())


def test_holding_any_one_of_the_declared_perms_is_enough() -> None:
    guard = _sensitive_guard(a_session(permissions=["system:user:query"], roles=[]))

    assert guard(("system:user:edit", "system:user:query"))


def test_an_unrelated_perm_does_not_unmask() -> None:
    guard = _sensitive_guard(a_session(permissions=["system:post:list"], roles=[]))

    assert not guard((EDIT,))


def test_a_wildcard_perm_covers_declared_fields() -> None:
    """通配的匹配规则复用 permission/matcher，这里只确认它确实走到了那条路上。"""
    guard = _sensitive_guard(a_session(permissions=["system:*"], roles=[]))

    assert guard((EDIT,))


def test_a_wildcard_perm_still_does_not_cover_a_field_without_perms() -> None:
    """空 perms 根本走不到 satisfies，所以再全的通配也命中不了——这正是要特判管理员的原因。"""
    guard = _sensitive_guard(a_session(permissions=["*:*:*"], roles=[]))

    assert not guard(())


def test_the_super_admin_sees_everything_including_fields_without_perms() -> None:
    guard = _sensitive_guard(a_session(permissions=[], roles=[SUPER_ADMIN_ROLE_KEY]))

    assert guard(())
    assert guard((EDIT,))


def test_the_tenant_admin_is_privileged_only_when_multi_tenancy_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """单租户部署下 `admin` 就是一个普通业务角色，凭它放行等于谁都能自己配出特权。"""
    session = a_session(permissions=[], roles=[TENANT_ADMIN_ROLE_KEY])

    monkeypatch.setenv("TENANT_ENABLED", "true")
    get_settings.cache_clear()
    assert _sensitive_guard(session)(())

    monkeypatch.setenv("TENANT_ENABLED", "false")
    get_settings.cache_clear()
    assert not _sensitive_guard(session)(())

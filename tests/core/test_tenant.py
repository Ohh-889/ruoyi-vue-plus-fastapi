import pytest

from app.core.tenant import (
    MissingTenantContext,
    get_current_tenant_id,
    require_current_tenant_id,
    set_current_tenant_id,
    tenant_scope,
)


def test_no_tenant_is_set_by_default() -> None:
    assert get_current_tenant_id() is None


def test_the_current_tenant_is_visible_inside_the_scope() -> None:
    with tenant_scope("000007"):
        assert get_current_tenant_id() == "000007"

    assert get_current_tenant_id() is None


def test_a_nested_scope_restores_the_outer_tenant() -> None:
    """退出内层直接置 None 的话，会把外层的上下文一起清掉。"""
    with tenant_scope("000001"):
        with tenant_scope("000002"):
            assert get_current_tenant_id() == "000002"

        assert get_current_tenant_id() == "000001"


def test_the_tenant_is_restored_even_when_the_body_raises() -> None:
    with pytest.raises(ValueError), tenant_scope("000007"):
        raise ValueError("boom")

    assert get_current_tenant_id() is None


def test_requiring_a_tenant_returns_it_inside_a_scope() -> None:
    with tenant_scope("000007"):
        assert require_current_tenant_id() == "000007"


def test_requiring_a_tenant_outside_any_scope_raises() -> None:
    """拿到 None 还往下写，会落一行不属于任何租户的数据，谁都查不到也删不掉。"""
    with pytest.raises(MissingTenantContext):
        require_current_tenant_id()


def test_setting_the_tenant_without_a_scope_sticks() -> None:
    """请求入口用的是这个：设完就走，不复位。"""
    set_current_tenant_id("000007")

    assert get_current_tenant_id() == "000007"

    set_current_tenant_id(None)

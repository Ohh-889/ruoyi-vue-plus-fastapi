import pytest

from app.core.tenant import (
    MissingTenantContext,
    cross_tenant,
    get_current_tenant_id,
    is_cross_tenant,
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


def test_queries_are_scoped_to_one_tenant_by_default() -> None:
    assert is_cross_tenant() is False


def test_the_cross_tenant_flag_is_visible_inside_the_scope() -> None:
    with cross_tenant():
        assert is_cross_tenant() is True

    assert is_cross_tenant() is False


def test_leaving_a_nested_cross_tenant_scope_keeps_the_outer_one_open() -> None:
    """内层退出直接置 False 的话，外层剩下的查询会悄悄变回只看当前租户。"""
    with cross_tenant():
        with cross_tenant():
            pass

        assert is_cross_tenant() is True


def test_the_cross_tenant_flag_is_restored_even_when_the_body_raises() -> None:
    with pytest.raises(ValueError), cross_tenant():
        raise ValueError("boom")

    assert is_cross_tenant() is False


def test_switching_tenants_inside_a_cross_tenant_block_does_not_close_it() -> None:
    """两个上下文互不干扰：一个管补哪家的条件，一个管补不补。"""
    with cross_tenant(), tenant_scope("000007"):
        assert is_cross_tenant() is True
        assert get_current_tenant_id() == "000007"

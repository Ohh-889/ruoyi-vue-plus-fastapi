import pytest

from app.infra.db.identity import (
    Operator,
    get_current_operator,
    operator_scope,
    set_current_operator,
)


def test_nobody_is_operating_by_default() -> None:
    assert get_current_operator() is None


def test_the_operator_is_visible_inside_the_scope() -> None:
    with operator_scope(Operator(user_id=7, dept_id=3)):
        assert get_current_operator() == Operator(user_id=7, dept_id=3)

    assert get_current_operator() is None


def test_a_nested_scope_restores_the_outer_operator() -> None:
    with operator_scope(Operator(user_id=1)):
        with operator_scope(Operator(user_id=2)):
            assert get_current_operator() == Operator(user_id=2)

        assert get_current_operator() == Operator(user_id=1)


def test_the_operator_is_restored_even_when_the_body_raises() -> None:
    with pytest.raises(ValueError), operator_scope(Operator(user_id=7)):
        raise ValueError("boom")

    assert get_current_operator() is None


def test_an_operator_without_a_department_is_allowed() -> None:
    """没挂部门的账号照样能写数据，create_dept 留空。"""
    with operator_scope(Operator(user_id=7)):
        operator = get_current_operator()

    assert operator is not None
    assert operator.dept_id is None


def test_setting_the_operator_without_a_scope_sticks() -> None:
    """请求入口用的是这个：设完就走，不复位。"""
    set_current_operator(Operator(user_id=7))

    assert get_current_operator() == Operator(user_id=7)

    set_current_operator(None)

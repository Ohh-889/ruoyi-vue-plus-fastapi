import pytest
from sqlalchemy import Table

from app.infra.db import Base
from app.infra.db.tenant import (
    MissingTenantContext,
    get_current_tenant_id,
    require_current_tenant_id,
    tenant_scope,
)

# 只导入不使用：模型要先注册进 metadata，下面那条约束才检查得到它。
from app.modules.user import models  # noqa: F401


def _tenant_scoped_tables() -> list[Table]:
    return [table for table in Base.metadata.tables.values() if "tenant_id" in table.columns]


def _leading_columns(table: Table) -> set[str]:
    """所有索引和约束的最左列。MySQL 的最左前缀规则让这些列都能单独走索引。"""
    leading = {next(iter(index.columns)).name for index in table.indexes}
    leading |= {
        next(iter(constraint.columns)).name
        for constraint in table.constraints
        if len(constraint.columns) > 0
    }
    return leading


def test_there_is_something_to_check() -> None:
    """下面那条断言在没有租户表时会空转通过，先确认它真的在看东西。"""
    assert _tenant_scoped_tables()


@pytest.mark.parametrize("table", _tenant_scoped_tables(), ids=lambda t: t.name)
def test_a_tenant_scoped_table_can_filter_by_tenant_through_an_index(table: Table) -> None:
    """tenant_id 必须是某个索引的最左列，否则每条按租户过滤的查询都是全表扫描。

    TenantScoped 故意不建单列索引，实际查询几乎总是"租户 + 别的条件"，单列索引和那些复合
    索引重复。代价是可能忘记建，所以卡在这里。
    """
    assert "tenant_id" in _leading_columns(table)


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

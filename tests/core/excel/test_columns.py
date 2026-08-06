from typing import Annotated

import pytest
from pydantic import BaseModel

from app.core.excel.columns import Column, columns_of


class Row(BaseModel):
    user_id: Annotated[int, Column("用户序号", width=10)]
    internal: str = ""
    username: Annotated[str, Column("登录名称")]


def test_columns_follow_field_declaration_order() -> None:
    specs = columns_of(Row)

    assert [spec.column.header for spec in specs] == ["用户序号", "登录名称"]


def test_fields_without_a_column_are_not_exported() -> None:
    specs = columns_of(Row)

    assert [spec.field for spec in specs] == ["user_id", "username"]


def test_default_width_applies_when_not_given() -> None:
    specs = columns_of(Row)

    assert specs[0].column.width == 10
    assert specs[1].column.width == 20


def test_duplicate_headers_are_rejected() -> None:
    class Clashing(BaseModel):
        a: Annotated[str, Column("名称")]
        b: Annotated[str, Column("名称")]

    with pytest.raises(ValueError, match="同一个表头"):
        columns_of(Clashing)


def test_a_field_may_carry_only_one_column() -> None:
    class Doubled(BaseModel):
        a: Annotated[str, Column("甲"), Column("乙")]

    with pytest.raises(ValueError, match="只能标一个"):
        columns_of(Doubled)


def test_a_model_without_any_column_is_rejected() -> None:
    class Bare(BaseModel):
        a: str

    with pytest.raises(ValueError, match="没有任何标了 Column"):
        columns_of(Bare)

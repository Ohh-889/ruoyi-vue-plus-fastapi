"""SQLAlchemy 排序拼装。

排序字段的白名单、默认顺序是每张表自己的知识，留在各仓储；这里只处理所有列表都相同的部分：
把校验过的 `SortItem` 翻成 ORDER BY，并在末尾补一列主键。

补主键这一层不是可选项。排序列的值允许重复（同一秒的几十条操作日志、同一个 post_sort 的几个
岗位），数据库对并列行的返回顺序不作保证，翻页时这几条会重复出现或者整条漏掉。所以调用方给的
`default` 只写显示顺序，主键由这里统一补，忘不掉。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import ColumnElement, Select
from sqlalchemy.orm import QueryableAttribute

from app.core.pagination import SortDirection, SortItem

# 白名单里放的是 Model.xxx 这类 ORM 属性，它不继承 ColumnElement，靠 __clause_element__
# 在运行时交出真正的列，两种都要收
type SortColumn = ColumnElement[Any] | QueryableAttribute[Any]


def apply_sort[T](
    stmt: Select[tuple[T]],
    sort: tuple[SortItem, ...],
    *,
    columns: Mapping[str, SortColumn],
    tiebreak_field: str,
    default: Sequence[SortColumn] = (),
    tiebreak_direction: SortDirection = SortDirection.ASC,
) -> Select[tuple[T]]:
    """按前端要求排序，没要求就按 `default` 加主键。

    `columns` 是前端字段名到列的白名单，`tiebreak_field` 是其中代表主键的那个 —— 前端已经按
    它排过就不再补一遍。字段名不在白名单里的在接口层已经被拦下了，这里直接下标取，取不到说明
    白名单和接口层的校验对不上，该响亮地炸。
    """
    if not sort:
        return stmt.order_by(*default, _directed(columns[tiebreak_field], tiebreak_direction))

    for item in sort:
        stmt = stmt.order_by(_directed(columns[item.field], item.direction))
    if all(item.field != tiebreak_field for item in sort):
        stmt = stmt.order_by(_directed(columns[tiebreak_field], tiebreak_direction))
    return stmt


def _directed(column: SortColumn, direction: SortDirection) -> ColumnElement[Any]:
    return column.asc() if direction is SortDirection.ASC else column.desc()

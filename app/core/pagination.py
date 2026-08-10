"""分页的入参和出参。

字段名对齐前端 skyroc-admin 的 Api.Common.PaginatingQueryRecord：
records / current / size / total。前端所有表格组件都按这四个字段取数，改一个字母
就是全站故障，所以只能有一份定义，不能让每个模块自己写 page / pageSize / pageNum。
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Awaitable, Callable, Container
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

_MAX_SORT_FIELDS = 5
_SORT_FIELD_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


@dataclass(frozen=True, slots=True)
class PageWindow:
    """应用层和数据层共用的分页窗口，不带 HTTP 或 ORM 语义。"""

    current: int
    size: int

    def __post_init__(self) -> None:
        if self.current < 1:
            raise ValueError("页码必须从 1 开始")
        if self.size < 1:
            raise ValueError("每页条数必须大于 0")

    @property
    def offset(self) -> int:
        return (self.current - 1) * self.size


@dataclass(frozen=True, slots=True)
class PageResult[T]:
    """用例返回的一页数据，API 层再决定对外字段名。"""

    records: list[T]
    total: int

    def map[U](self, transform: Callable[[T], U]) -> PageResult[U]:
        """只转换当前页记录，总数保持不变。"""
        return PageResult(
            records=[transform(record) for record in self.records],
            total=self.total,
        )


async def iter_pages[T](
    fetch: Callable[[PageWindow], Awaitable[PageResult[T]]], *, size: int
) -> AsyncIterator[list[T]]:
    """反复调 `fetch` 把整个结果集一页一页交出来，导出这类不能整表进内存的场景用它。

    翻的是 offset，所以边翻边有人增删时，页边界上可能重复或漏掉一行。换成按 id 游标能避免，
    但那样就不支持按任意列排序了，而导出要跟着列表页的排序走。

    拿到 `total` 就停，最后一页正好填满时不会再多打一次必然为空的查询。
    """
    current = 1
    while True:
        result = await fetch(PageWindow(current, size))
        if not result.records:
            return
        yield result.records
        if current * size >= result.total:
            return
        current += 1


class SortDirection(StrEnum):
    """数据库排序方向。"""

    ASC = "asc"
    DESC = "desc"


@dataclass(frozen=True, slots=True)
class SortItem:
    """一项已经校验过格式、尚未映射到数据库列的排序要求。"""

    field: str
    direction: SortDirection


class PageQuery(BaseModel):
    """列表接口的分页入参，作为查询参数模型或 body 基类使用。"""

    current: int = Field(1, ge=1, description="页码，从 1 开始")
    # 上限是防御性的。没有它，一个 size=1000000 就能让数据库和内存一起躺下，
    # 而这种请求通常不是攻击，是前端传错。要全量数据请写专门的导出接口。
    size: int = Field(10, ge=1, le=100, description="每页条数")

    @property
    def offset(self) -> int:
        """给 SQL `OFFSET` 用的偏移量。"""
        return (self.current - 1) * self.size

    def to_window(self) -> PageWindow:
        """API 查询参数转换成内部分页窗口。"""
        return PageWindow(current=self.current, size=self.size)


class SortQuery(BaseModel):
    """RuoYi `orderByColumn/isAsc` 排序协议，不含分页。

    和分页分开是因为导出接口要排序但不要分页：导出的是筛选条件命中的全部数据，收下
    current/size 只会让 Swagger 上多出两个填了不生效的参数。
    """

    model_config = ConfigDict(populate_by_name=True)

    order_by_column: str | None = Field(
        None,
        alias="orderByColumn",
        max_length=200,
        description="排序字段，多个字段用逗号分隔",
    )
    is_asc: str | None = Field(
        None,
        alias="isAsc",
        max_length=100,
        description="asc/desc，单个方向可作用于全部字段",
    )

    @model_validator(mode="after")
    def _validate_sort(self) -> SortQuery:
        _parse_sort_items(self.order_by_column, self.is_asc)
        return self

    def to_sort(self) -> tuple[SortItem, ...]:
        """解析排序协议；业务查询还必须把字段映射到自己的白名单列。"""
        return _parse_sort_items(self.order_by_column, self.is_asc)

    def check_sort_fields(self, allowed: Container[str]) -> None:
        """按本查询支持的字段名过一遍，不认识的直接拒。

        这道闸不能省：仓储是拿字段名下标去取列的，放进去就是 KeyError 500，而且字段名会原样
        进 ORDER BY。各查询在自己的 `model_validator` 里调它。
        """
        unsupported = [item.field for item in self.to_sort() if item.field not in allowed]
        if unsupported:
            raise ValueError(f"不支持按 {','.join(unsupported)} 排序")


class SortablePageQuery(PageQuery, SortQuery):
    """支持 RuoYi `orderByColumn/isAsc` 协议的分页入参。"""


class RuoYiBaseQuery(BaseModel):
    """RuoYi BaseEntity 中可复用的列表查询字段。"""

    model_config = ConfigDict(populate_by_name=True)

    search_value: str | None = Field(None, alias="searchValue", max_length=200)
    begin_time: datetime | None = Field(None, alias="beginTime")
    end_time: datetime | None = Field(None, alias="endTime")
    params_begin_time: datetime | None = Field(None, alias="params[beginTime]")
    params_end_time: datetime | None = Field(None, alias="params[endTime]")

    @model_validator(mode="after")
    def _validate_ranges(self) -> RuoYiBaseQuery:
        begin = _resolve_compatible_value(
            self.begin_time,
            self.params_begin_time,
            field_name="beginTime",
        )
        end = _resolve_compatible_value(
            self.end_time,
            self.params_end_time,
            field_name="endTime",
        )
        if begin is not None and end is not None and begin > end:
            raise ValueError("开始时间不能晚于结束时间")
        return self

    @property
    def range_begin(self) -> datetime | None:
        """兼容直接日期参数和 RuoYi 的 `params[beginTime]`。"""
        return _resolve_compatible_value(
            self.begin_time,
            self.params_begin_time,
            field_name="beginTime",
        )

    @property
    def range_end(self) -> datetime | None:
        """兼容直接日期参数和 RuoYi 的 `params[endTime]`。"""
        return _resolve_compatible_value(
            self.end_time,
            self.params_end_time,
            field_name="endTime",
        )


class RuoYiPageQuery(SortablePageQuery):
    """兼容 RuoYi `PageQuery` 参数名的分页查询基类。"""

    page_num: int | None = Field(None, alias="pageNum", ge=1, description="RuoYi 页码")
    page_size: int | None = Field(
        None,
        alias="pageSize",
        ge=1,
        le=100,
        description="RuoYi 每页条数",
    )

    @model_validator(mode="after")
    def _normalize_ruoyi_page(self) -> RuoYiPageQuery:
        if self.page_num is not None:
            if self.current != 1 and self.current != self.page_num:
                raise ValueError("current 和 pageNum 不能冲突")
            self.current = self.page_num
        if self.page_size is not None:
            if self.size != 10 and self.size != self.page_size:
                raise ValueError("size 和 pageSize 不能冲突")
            self.size = self.page_size
        return self


class Page[T](BaseModel):
    """列表接口的返回数据，配合信封使用：`response_model=R[Page[UserResponse]]`。"""

    records: list[T] = Field(default_factory=list, description="当前页数据")
    total: int = Field(0, ge=0, description="总条数")
    current: int = Field(1, description="页码")
    size: int = Field(10, description="每页条数")

    @classmethod
    def of(cls, records: list[T], *, total: int, query: PageQuery) -> Page[T]:
        """从查询条件回填 current/size，省得每个接口手抄一遍。"""
        return cls(records=records, total=total, current=query.current, size=query.size)

    @classmethod
    def from_result(cls, result: PageResult[T], *, query: PageQuery) -> Page[T]:
        """应用分页结果转换成对外响应。"""
        return cls.of(result.records, total=result.total, query=query)


def _parse_sort_items(order_by_column: str | None, is_asc: str | None) -> tuple[SortItem, ...]:
    fields_value = order_by_column.strip() if order_by_column else ""
    directions_value = is_asc.strip() if is_asc else ""
    if not fields_value and not directions_value:
        return ()
    if not fields_value or not directions_value:
        raise ValueError("排序字段和排序方向必须同时提供")

    fields = [field.strip() for field in fields_value.split(",")]
    if len(fields) > _MAX_SORT_FIELDS:
        raise ValueError(f"一次最多按 {_MAX_SORT_FIELDS} 个字段排序")
    if any(not field or _SORT_FIELD_PATTERN.fullmatch(field) is None for field in fields):
        raise ValueError("排序字段格式有误")

    raw_directions = [direction.strip().lower() for direction in directions_value.split(",")]
    normalized = [
        {"ascending": "asc", "descending": "desc"}.get(direction, direction)
        for direction in raw_directions
    ]
    if len(normalized) == 1:
        normalized *= len(fields)
    elif len(normalized) != len(fields):
        raise ValueError("排序字段和排序方向数量不一致")

    try:
        directions = [SortDirection(direction) for direction in normalized]
    except ValueError as exc:
        raise ValueError("排序方向只能是 asc 或 desc") from exc
    return tuple(
        SortItem(field=field, direction=direction)
        for field, direction in zip(fields, directions, strict=True)
    )


def _resolve_compatible_value[T](
    direct_value: T | None,
    ruoyi_value: T | None,
    *,
    field_name: str,
) -> T | None:
    if direct_value is not None and ruoyi_value is not None and direct_value != ruoyi_value:
        raise ValueError(f"{field_name} 和 params[{field_name}] 不能冲突")
    return ruoyi_value if ruoyi_value is not None else direct_value

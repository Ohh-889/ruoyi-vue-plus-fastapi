"""导入：按批把表格读成行模型。

单行校验失败不抛异常，收进 RowError 跟着批次交回去。一个格子填错就中断整批导入是最糟的
导入体验，用户得反复上传才能找齐所有错。整个文件级别的问题（读不出来、缺列、超上限）才抛。

按表头文案匹配列，不按列序号：用户在 Excel 里挪了一列的位置不该把数据导错。

calamine 的两个取值习惯要在这里抹平，不然可选字段和必填校验全是错的：空格子返回空字符串
而不是 None，整数返回 float。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, BinaryIO

from anyio import to_thread
from pydantic import BaseModel, ValidationError
from python_calamine import CalamineError, CalamineSheet, CalamineWorkbook, load_workbook

from app.config import get_settings
from app.core.excel.columns import ColumnSpec, columns_of
from app.core.excel.exceptions import ExcelFormatError, ExcelTooManyRows

# 一批读多少行。批越大线程切换越少，但一批的结果要整个留在内存里等调用方消费完。
DEFAULT_BATCH_SIZE = 500

# 迭代出来的一行：(行号, 各列的值)
_Cursor = Iterator[tuple[int, list[Any]]]


@dataclass(frozen=True, slots=True)
class Row[T]:
    """一行读进来的数据。

    number 是 Excel 里的真实行号，从 1 开始。落库时的业务错误也要带着它报回去，
    否则用户拿到"用户名重复"却不知道是哪一行。
    """

    number: int
    data: T


@dataclass(frozen=True, slots=True)
class RowError:
    """某一行没通过校验。"""

    number: int
    message: str


@dataclass(frozen=True, slots=True)
class RowBatch[T]:
    """一批的结果，成功的和失败的都在里面。"""

    rows: tuple[Row[T], ...]
    errors: tuple[RowError, ...]

    def __len__(self) -> int:
        return len(self.rows) + len(self.errors)


async def read_batches[T: BaseModel](
    source: str | Path | BinaryIO,
    model: type[T],
    *,
    sheet: str | int = 0,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_rows: int | None = None,
    context: dict[str, Any] | None = None,
) -> AsyncIterator[RowBatch[T]]:
    """按批读，读到没有为止。

    source 给路径最省内存，上传上来的文件本来就在磁盘上（Starlette 超过阈值会落盘）。

    每批的解析和校验都在工作线程里跑，交回事件循环之后调用方可以边读边落库，
    整张表不需要同时在内存里。

    context 原样传给 Pydantic 的校验上下文，行模型的 validator 用 `info.context` 取。
    要拿运行期数据（字典文案这类）才能判对错的列靠它：换成读进来之后再转换，那一步的失败
    就落在批次外面，行号和"这一行没进去"的结论都得自己再拼一遍。
    """
    limit = get_settings().excel_import_max_rows if max_rows is None else max_rows
    specs = columns_of(model)

    book = await to_thread.run_sync(partial(_load, source))
    cursor = enumerate(_rows_of(_sheet_of(book, sheet)), start=1)
    positions = await to_thread.run_sync(partial(_read_header, cursor, specs))

    total = 0
    while True:
        batch: RowBatch[T] | None = await to_thread.run_sync(
            partial(_read_batch, cursor, positions, specs, model, batch_size, context)
        )
        if batch is None:
            return
        total += len(batch)
        if total > limit:
            raise ExcelTooManyRows(
                f"导入行数超过上限 {limit}",
                public_message=f"单次导入最多 {limit} 行，请拆分文件后重试",
            )
        yield batch


def _load(source: str | Path | BinaryIO) -> CalamineWorkbook:
    try:
        return load_workbook(str(source) if isinstance(source, str | Path) else source)
    except CalamineError as exc:
        raise ExcelFormatError(f"文件解析失败：{exc}") from exc


def _sheet_of(book: CalamineWorkbook, sheet: str | int) -> CalamineSheet:
    try:
        if isinstance(sheet, str):
            return book.get_sheet_by_name(sheet)
        return book.get_sheet_by_index(sheet)
    except CalamineError as exc:
        raise ExcelFormatError(
            f"找不到工作表 {sheet!r}：{exc}",
            public_message=f"文件里没有名为 {sheet!r} 的工作表",
        ) from exc


def _rows_of(sheet: CalamineSheet) -> Iterator[list[Any]]:
    """惰性逐行迭代，空 sheet 先拦下来。

    一个格子都没写过的 sheet 上调 iter_rows() 会让 calamine 的 Rust 层 panic，抛出来的
    PanicException 直接继承 BaseException，异常处理器的 except Exception 拦不住，用户传个
    空文件就能换来一个 500。start 为 None 就是"没有使用区域"，在这里挡掉。
    """
    if sheet.start is None:
        return iter(())
    return sheet.iter_rows()


def _read_header(cursor: _Cursor, specs: tuple[ColumnSpec, ...]) -> tuple[int, ...]:
    """找到表头行，返回每个字段该取第几列。

    表头之前的空行跳过：从别处另存出来的表格经常在最上面留几行空的。
    """
    for _, values in cursor:
        cells = [_text(value) for value in values]
        if not any(cells):
            continue

        missing = [spec.column.header for spec in specs if spec.column.header not in cells]
        if missing:
            raise ExcelFormatError(
                f"表头缺列：{missing}",
                public_message=f"文件缺少这些列：{'、'.join(missing)}，请使用下载的模板填写",
            )
        return tuple(cells.index(spec.column.header) for spec in specs)

    raise ExcelFormatError("文件里没有表头行", public_message="文件是空的，没有读到表头")


def _read_batch[T: BaseModel](
    cursor: _Cursor,
    positions: tuple[int, ...],
    specs: tuple[ColumnSpec, ...],
    model: type[T],
    size: int,
    context: dict[str, Any] | None,
) -> RowBatch[T] | None:
    """推进游标读一批，读完返回 None。"""
    rows: list[Row[T]] = []
    errors: list[RowError] = []

    for number, values in cursor:
        # 中间的空行是手打表格的常态，跳过而不是报一条"必填项为空"
        if not any(_text(value) for value in values):
            continue

        payload = {
            spec.field: _cell(values, position)
            for spec, position in zip(specs, positions, strict=True)
        }
        try:
            rows.append(Row(number, model.model_validate(payload, context=context)))
        except ValidationError as exc:
            errors.append(RowError(number, _message(exc, specs)))

        if len(rows) + len(errors) >= size:
            break

    if not rows and not errors:
        return None
    return RowBatch(tuple(rows), tuple(errors))


def _cell(values: list[Any], position: int) -> Any:
    """取一个格子的值，空的一律归成 None。

    这一行可能比表头短（右边几列没填时 calamine 不会补齐），越界当空处理。
    """
    if position >= len(values):
        return None
    value = values[position]
    if isinstance(value, str):
        return value.strip() or None
    return value


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value.strip() if isinstance(value, str) else str(value)


def _message(exc: ValidationError, specs: tuple[ColumnSpec, ...]) -> str:
    """把校验错误翻成用户能对着改的话。

    报表头文案而不是字段名：用户看到的是"登录名称"，不知道 username 是哪一列。
    """
    headers = {spec.field: spec.column.header for spec in specs}
    parts = []
    for error in exc.errors():
        field = str(error["loc"][0]) if error["loc"] else ""
        parts.append(f"{headers.get(field, field)}：{_reason(error['msg'])}")
    return "；".join(parts)


def _reason(message: str) -> str:
    """validator 里自己抛的 ValueError，pydantic 会加上 "Value error, " 前缀。

    这句英文对填表格的人没有意义，行模型写了中文提示的话应该原样给他看到。
    """
    return message.removeprefix("Value error, ")

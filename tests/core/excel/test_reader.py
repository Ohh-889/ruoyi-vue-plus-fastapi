from pathlib import Path
from typing import Annotated

import pytest
from pydantic import BaseModel, Field

from app.core.excel.columns import Column
from app.core.excel.exceptions import ExcelFormatError, ExcelTooManyRows
from app.core.excel.reader import RowBatch, read_batches


class Row(BaseModel):
    user_id: Annotated[int, Column("用户序号")]
    username: Annotated[str, Column("登录名称")] = Field(min_length=2)
    remark: Annotated[str | None, Column("备注")] = None


HEADER = ["用户序号", "登录名称", "备注"]


async def collect(path: Path, *, max_rows: int = 100, **kwargs) -> RowBatch[Row]:
    rows = []
    errors = []
    async for batch in read_batches(path, Row, max_rows=max_rows, **kwargs):
        rows.extend(batch.rows)
        errors.extend(batch.errors)
    return RowBatch(tuple(rows), tuple(errors))


async def test_rows_are_parsed_into_the_model(make_xlsx) -> None:
    path = make_xlsx([HEADER, [1, "ohh", "备注1"], [2, "lee", None]])

    batch = await collect(path)

    assert [row.data.user_id for row in batch.rows] == [1, 2]
    assert [row.data.remark for row in batch.rows] == ["备注1", None]


async def test_row_numbers_match_the_real_excel_rows(make_xlsx) -> None:
    path = make_xlsx([HEADER, [1, "ohh", None]])

    batch = await collect(path)

    assert batch.rows[0].number == 2


async def test_blank_rows_above_the_header_are_skipped(make_xlsx) -> None:
    path = make_xlsx([HEADER, [1, "ohh", None]], start=3)

    batch = await collect(path)

    assert batch.rows[0].number == 5


async def test_columns_are_matched_by_header_not_by_position(make_xlsx) -> None:
    path = make_xlsx([["备注", "登录名称", "用户序号"], ["备注1", "ohh", 9]])

    batch = await collect(path)

    assert batch.rows[0].data.user_id == 9
    assert batch.rows[0].data.remark == "备注1"


async def test_blank_rows_between_data_are_skipped(make_xlsx) -> None:
    path = make_xlsx([HEADER, [1, "ohh", None], [None, None, None], [2, "lee", None]])

    batch = await collect(path)

    assert [row.number for row in batch.rows] == [2, 4]
    assert batch.errors == ()


async def test_a_bad_row_does_not_stop_the_rest(make_xlsx) -> None:
    path = make_xlsx([HEADER, [1, "x", None], [2, "lee", None]])

    batch = await collect(path)

    assert [row.data.username for row in batch.rows] == ["lee"]
    assert len(batch.errors) == 1


async def test_row_errors_name_the_column_the_user_sees(make_xlsx) -> None:
    path = make_xlsx([HEADER, ["不是数字", "ohh", None]])

    batch = await collect(path)

    assert batch.errors[0].number == 2
    assert batch.errors[0].message.startswith("用户序号：")


async def test_missing_columns_are_reported_by_name(make_xlsx) -> None:
    path = make_xlsx([["用户序号"], [1]])

    with pytest.raises(ExcelFormatError) as caught:
        await collect(path)

    assert "登录名称" in caught.value.public_message
    assert "备注" in caught.value.public_message


async def test_an_empty_file_is_a_format_error(make_xlsx) -> None:
    path = make_xlsx([])

    with pytest.raises(ExcelFormatError, match="没有表头行"):
        await collect(path)


async def test_a_non_excel_file_is_a_format_error(tmp_path: Path) -> None:
    path = tmp_path / "note.xlsx"
    path.write_bytes(b"just some text")

    with pytest.raises(ExcelFormatError, match="解析失败"):
        await collect(path)


async def test_an_unknown_sheet_name_is_a_format_error(make_xlsx) -> None:
    path = make_xlsx([HEADER, [1, "ohh", None]])

    with pytest.raises(ExcelFormatError):
        await collect(path, sheet="不存在")


async def test_rows_are_handed_over_in_batches(make_xlsx) -> None:
    path = make_xlsx([HEADER, *[[index, f"u{index}", None] for index in range(5)]])

    sizes = [len(batch) async for batch in read_batches(path, Row, batch_size=2, max_rows=100)]

    assert sizes == [2, 2, 1]


async def test_exceeding_max_rows_fails_loudly(make_xlsx) -> None:
    path = make_xlsx([HEADER, *[[index, f"u{index}", None] for index in range(5)]])

    with pytest.raises(ExcelTooManyRows, match="超过上限 3"):
        await collect(path, max_rows=3)


async def test_short_rows_are_read_as_empty_cells(make_xlsx) -> None:
    path = make_xlsx([HEADER, [1, "ohh"]])

    batch = await collect(path)

    assert batch.rows[0].data.remark is None


async def test_whitespace_only_cells_count_as_empty(make_xlsx) -> None:
    path = make_xlsx([HEADER, [1, "ohh", "   "]])

    batch = await collect(path)

    assert batch.rows[0].data.remark is None

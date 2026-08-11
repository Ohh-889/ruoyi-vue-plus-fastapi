import zipfile
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import pytest
from pydantic import BaseModel
from python_calamine import load_workbook

from app.core.excel import writer as writer_module
from app.core.excel.columns import Column
from app.core.excel.exceptions import ExcelTooManyRows
from app.core.excel.writer import open_workbook
from app.core.sensitive import Sensitive, Strategy, guard_scope


class Sex(StrEnum):
    MALE = "男"
    FEMALE = "女"


class Row(BaseModel):
    user_id: Annotated[int, Column("用户序号", width=10)]
    username: Annotated[str, Column("登录名称")]
    sex: Annotated[Sex, Column("用户性别")]
    balance: Annotated[float | None, Column("余额")] = None
    enabled: Annotated[bool, Column("启用")] = True
    created_at: Annotated[datetime | None, Column("创建时间", fmt="yyyy-mm-dd hh:mm:ss")] = None


def read_back(path: Path, sheet: int = 0) -> list[list]:
    return list(load_workbook(str(path)).get_sheet_by_index(sheet).iter_rows())


async def export(rows: list[Row], tmp_path: Path, **kwargs) -> Path:
    async with open_workbook(Row, sheet_name="用户数据", tmp_dir=str(tmp_path), **kwargs) as w:
        await w.add(rows)
    return w.path


async def test_header_comes_from_the_column_declarations(tmp_path: Path) -> None:
    path = await export([], tmp_path)

    assert read_back(path)[0] == ["用户序号", "登录名称", "用户性别", "余额", "启用", "创建时间"]


async def test_values_survive_a_round_trip(tmp_path: Path) -> None:
    row = Row(
        user_id=7,
        username="ohh",
        sex=Sex.MALE,
        balance=12.5,
        enabled=False,
        created_at=datetime(2026, 8, 7, 10, 30),
    )

    path = await export([row], tmp_path)

    assert read_back(path)[1] == [7, "ohh", "男", 12.5, False, datetime(2026, 8, 7, 10, 30)]


async def test_none_leaves_the_cell_empty(tmp_path: Path) -> None:
    path = await export([Row(user_id=1, username="a", sex=Sex.FEMALE)], tmp_path)

    assert read_back(path)[1] == [1, "a", "女", "", True, ""]


async def test_timezone_aware_datetimes_do_not_blow_up(tmp_path: Path) -> None:
    row = Row(
        user_id=1, username="a", sex=Sex.MALE, created_at=datetime(2026, 8, 7, 2, 0, tzinfo=UTC)
    )

    path = await export([row], tmp_path)

    assert read_back(path)[1][5] == datetime(2026, 8, 7, 2, 0)


async def test_leading_equals_is_written_as_text_not_a_formula(tmp_path: Path) -> None:
    row = Row(user_id=1, username="=cmd|'/c calc'!A1", sex=Sex.MALE)

    path = await export([row], tmp_path)

    assert read_back(path)[1][1] == "=cmd|'/c calc'!A1"
    with zipfile.ZipFile(path) as archive:
        assert b"<f>" not in archive.read("xl/worksheets/sheet1.xml")


async def test_exceeding_max_rows_fails_loudly(tmp_path: Path) -> None:
    rows = [Row(user_id=index, username="a", sex=Sex.MALE) for index in range(3)]

    with pytest.raises(ExcelTooManyRows, match="超过上限 2"):
        await export(rows, tmp_path, max_rows=2)


async def test_the_temp_file_is_removed_when_the_export_fails(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        async with open_workbook(Row, tmp_dir=str(tmp_path)) as w:
            await w.add([Row(user_id=1, username="a", sex=Sex.MALE)])
            path = w.path
            raise RuntimeError("落库那边炸了")

    assert not path.exists()


async def test_rows_roll_over_into_a_new_sheet(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(writer_module, "_SHEET_DATA_LIMIT", 2)
    rows = [Row(user_id=index, username=f"u{index}", sex=Sex.MALE) for index in range(3)]

    path = await export(rows, tmp_path)

    assert load_workbook(str(path)).sheet_names == ["用户数据", "用户数据(2)"]
    assert [row[1] for row in read_back(path, 1)] == ["登录名称", "u2"]


async def test_written_counts_data_rows_only(tmp_path: Path) -> None:
    async with open_workbook(Row, tmp_dir=str(tmp_path)) as w:
        await w.add([Row(user_id=1, username="a", sex=Sex.MALE)])
        await w.add([Row(user_id=2, username="b", sex=Sex.MALE)])

        assert w.written == 2


class SensitiveRow(BaseModel):
    username: Annotated[str, Column("登录名称")]
    phone: Annotated[str | None, Column("手机号码"), Sensitive(Strategy.PHONE, perms=["u:edit"])]


async def export_sensitive(rows: list[SensitiveRow], tmp_path: Path) -> Path:
    async with open_workbook(SensitiveRow, sheet_name="用户", tmp_dir=str(tmp_path)) as w:
        await w.add(rows)
    return w.path


async def test_a_sensitive_column_is_masked_in_the_exported_file(tmp_path: Path) -> None:
    """写值走 getattr 不经过序列化，`Sensitive` 那条自动生效的路在导出上是断的。"""
    path = await export_sensitive([SensitiveRow(username="a", phone="17640125371")], tmp_path)

    assert read_back(path)[1] == ["a", "176****5371"]


async def test_a_sensitive_column_is_plain_for_someone_holding_the_perm(tmp_path: Path) -> None:
    with guard_scope(lambda perms: "u:edit" in perms):
        path = await export_sensitive([SensitiveRow(username="a", phone="17640125371")], tmp_path)

    assert read_back(path)[1] == ["a", "17640125371"]

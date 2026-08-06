"""导入侧测试用的表格构造工具。

直接用 xlsxwriter 拼原始表格，不经过本项目的 writer：读侧要验的恰恰是"用户交上来的表格
长得不规整"，而 writer 写出来的永远规整。
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from xlsxwriter import Workbook


@pytest.fixture
def make_xlsx(tmp_path: Path):
    """把若干行原样写成一个 xlsx，返回文件路径。"""

    def build(rows: Sequence[Sequence[Any]], *, name: str = "Sheet1", start: int = 0) -> Path:
        path = tmp_path / f"{name}.xlsx"
        book = Workbook(str(path))
        sheet = book.add_worksheet(name)
        for offset, values in enumerate(rows):
            for column, value in enumerate(values):
                if value is not None:
                    sheet.write(start + offset, column, value)
        book.close()
        return path

    return build

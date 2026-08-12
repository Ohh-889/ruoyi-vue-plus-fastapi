"""导出：把行分批写进磁盘上的 xlsx。

开着 constant_memory，一行写完就刷进临时文件，内存不随行数涨。代价是行必须按顺序写、
写过的格子不能回头改，导出场景下这两条都不构成限制。文件也不写 BytesIO —— 那样
constant_memory 省下来的内存又花回去了。

写值一律用按类型分的 write_string / write_number，不用泛型的 write()：后者见到 = 开头的
字符串会当公式写进去，用户昵称叫 =cmd|'/c calc'!A1 就是一次公式注入，中招的是打开这个
导出文件的人。写成字符串格子 Excel 不会去求值。

标了 `Sensitive` 的列在这里显式脱敏一次。取值走 getattr 而不是 model_dump，那条注解自动
生效的路（Pydantic 序列化）在导出上根本不经过，不补这一下同一个字段接口回掩码、导出回明文。
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Any

import structlog
from anyio import to_thread
from pydantic import BaseModel
from xlsxwriter import Workbook
from xlsxwriter.format import Format
from xlsxwriter.worksheet import Worksheet

from app.config import get_settings
from app.core.excel.columns import columns_of
from app.core.excel.exceptions import ExcelTooManyRows

logger = structlog.get_logger(__name__)

# 一个 sheet 最多 1048576 行，表头占掉一行。撞上去写出来的文件直接损坏，所以到点换 sheet。
_SHEET_DATA_LIMIT = 1_048_576 - 1
# sheet 名的长度上限，Excel 定的
_SHEET_NAME_LIMIT = 31

_DEFAULT_DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"


class WorkbookWriter:
    """一次导出。分批喂行，结束后从 path 取文件。

    不要直接构造，用 open_workbook：临时文件的删除要靠它兜。
    """

    def __init__(
        self,
        model: type[BaseModel],
        *,
        sheet_name: str,
        max_rows: int,
        tmp_dir: str | None = None,
    ) -> None:
        self._specs = columns_of(model)
        self._sheet_name = sheet_name
        self._max_rows = max_rows
        self._written = 0
        self._sheet_rows = 0
        self._sheet_index = 1

        # mkstemp 建好就关掉，xlsxwriter 自己按路径开。用 mkstemp 而不是 NamedTemporaryFile
        # 是因为文件要活到响应发完，比这个函数的作用域长。
        handle, path = tempfile.mkstemp(prefix="excel-export-", suffix=".xlsx", dir=tmp_dir)
        os.close(handle)
        self._path = Path(path)

        self._book = Workbook(
            path,
            {
                "constant_memory": True,
                "tmpdir": tmp_dir,
                # 没给 fmt 的日期列按这个显示，否则是一串序列号
                "default_date_format": _DEFAULT_DATE_FORMAT,
                # 带时区的 datetime 会让 xlsxwriter 直接抛错，Excel 里没有时区这个概念。
                # 数据库取出来的时间多半带时区，不抹掉的话导出在真实数据上必炸。
                "remove_timezone": True,
            },
        )
        self._header_format = self._book.add_format({"bold": True})
        self._formats: dict[str, Format] = {
            spec.field: self._book.add_format({"num_format": spec.column.fmt})
            for spec in self._specs
            if spec.column.fmt is not None
        }
        self._sheet = self._start_sheet()

    @property
    def path(self) -> Path:
        """写好的文件在哪。close() 之后才是完整的 xlsx。"""
        return self._path

    @property
    def written(self) -> int:
        """已经写进去多少数据行。"""
        return self._written

    async def add(self, rows: Sequence[BaseModel]) -> None:
        """写一批行。

        同步的写推进丢进工作线程：几万行的序列化在事件循环里跑会把整个进程的所有请求
        一起拖住。一批一次线程切换，代价随批次数而不是行数增长。
        """
        if not rows:
            return
        if self._written + len(rows) > self._max_rows:
            raise ExcelTooManyRows(
                f"导出行数超过上限 {self._max_rows}",
                public_message=(
                    f"导出行数超过上限 {self._max_rows} 行，请缩小筛选范围或改用 CSV 导出"
                ),
            )
        await to_thread.run_sync(partial(self._write_rows, rows))

    async def close(self) -> Path:
        """收尾并返回文件路径。close 要把整个 zip 组装出来，也放线程里。"""
        await to_thread.run_sync(self._book.close)
        return self._path

    async def discard(self) -> None:
        """出错时收摊：关掉 workbook，删临时文件。"""
        try:
            await to_thread.run_sync(self._book.close)
        except Exception:
            # 关不掉也要接着删文件，否则每次失败的导出都在临时目录里留一份
            logger.exception("导出中断后关闭 workbook 失败", path=str(self._path))
        self._path.unlink(missing_ok=True)

    def _start_sheet(self) -> Worksheet:
        sheet = self._book.add_worksheet(self._sheet_title())
        for index, spec in enumerate(self._specs):
            sheet.set_column(index, index, spec.column.width)
            sheet.write_string(0, index, spec.column.header, self._header_format)
        self._sheet_rows = 0
        return sheet

    def _sheet_title(self) -> str:
        if self._sheet_index == 1:
            return self._sheet_name[:_SHEET_NAME_LIMIT]
        # 截的是名字不是后缀，否则第 2、第 3 个 sheet 截完会重名，Excel 不允许
        suffix = f"({self._sheet_index})"
        return self._sheet_name[: _SHEET_NAME_LIMIT - len(suffix)] + suffix

    def _write_rows(self, rows: Sequence[BaseModel]) -> None:
        for row in rows:
            if self._sheet_rows >= _SHEET_DATA_LIMIT:
                self._sheet_index += 1
                self._sheet = self._start_sheet()
            line = self._sheet_rows + 1
            for index, spec in enumerate(self._specs):
                value = getattr(row, spec.field)
                if spec.sensitive is not None:
                    value = spec.sensitive.apply(value)
                self._write_cell(line, index, value, self._formats.get(spec.field))
            self._sheet_rows += 1
            self._written += 1

    def _write_cell(self, row: int, column: int, value: Any, fmt: Format | None) -> None:
        if value is None:
            return
        if isinstance(value, Enum):
            value = value.value
        # bool 要在数字前面判，它是 int 的子类
        if isinstance(value, bool):
            self._sheet.write_boolean(row, column, value, fmt)
        elif isinstance(value, str):
            self._sheet.write_string(row, column, value, fmt)
        elif isinstance(value, datetime | date | time):
            self._sheet.write_datetime(row, column, value, fmt)
        elif isinstance(value, int | float | Decimal):
            self._sheet.write_number(row, column, float(value), fmt)
        else:
            self._sheet.write_string(row, column, str(value), fmt)


@asynccontextmanager
async def open_workbook(
    model: type[BaseModel],
    *,
    sheet_name: str = "Sheet1",
    max_rows: int | None = None,
    tmp_dir: str | None = None,
) -> AsyncGenerator[WorkbookWriter]:
    """打开一次导出，正常退出自动收尾，出异常删掉临时文件。

    退出之后从 writer.path 取路径交给 xlsx_response —— 文件要活到响应发完，所以这里
    不删，删是响应的后台任务干的。
    """
    settings = get_settings()
    writer = WorkbookWriter(
        model,
        sheet_name=sheet_name,
        max_rows=settings.excel_export_max_rows if max_rows is None else max_rows,
        tmp_dir=(settings.excel_tmp_dir or None) if tmp_dir is None else tmp_dir,
    )
    try:
        yield writer
    except BaseException:
        await writer.discard()
        raise
    await writer.close()

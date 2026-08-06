"""Excel 导入导出。

写用 xlsxwriter（constant_memory，行落磁盘），读用 python-calamine（惰性逐行，顺带认
.xls / .xlsb / .ods）。两个库职责不重叠，一个只写一个只读，同一件事不会有两种做法。

列声明挂在 Pydantic 行模型的字段上，导出和导入读同一份::

    class UserRow(BaseModel):
        username: Annotated[str, Column("登录名称")]
        created_at: Annotated[datetime, Column("创建时间", width=20, fmt="yyyy-mm-dd hh:mm:ss")]

导出，一次一页，整张表不进内存::

    async with open_workbook(UserRow, sheet_name="用户数据") as writer:
        async for page in service.iter_pages(query):
            await writer.add(page)
    return xlsx_response(writer.path, "用户数据.xlsx")

导入，边读边落库，每行的校验结果分开收::

    async for batch in read_batches(path, UserRow):
        await service.save(batch.rows)
        failures.extend(batch.errors)

字典值的翻译（0 → 男）不在这层做，行模型组装出来的时候就该是成文的字符串。这里不认识
任何业务概念，去反查字典等于让 core 依赖业务模块。
"""

from app.core.excel.columns import Column, ColumnSpec, columns_of
from app.core.excel.exceptions import (
    ExcelError,
    ExcelFileTooLarge,
    ExcelFormatError,
    ExcelTooManyRows,
)
from app.core.excel.reader import Row, RowBatch, RowError, read_batches
from app.core.excel.response import XLSX_MEDIA_TYPE, content_disposition, xlsx_response
from app.core.excel.writer import WorkbookWriter, open_workbook

__all__ = [
    "XLSX_MEDIA_TYPE",
    "Column",
    "ColumnSpec",
    "ExcelError",
    "ExcelFileTooLarge",
    "ExcelFormatError",
    "ExcelTooManyRows",
    "Row",
    "RowBatch",
    "RowError",
    "WorkbookWriter",
    "columns_of",
    "content_disposition",
    "open_workbook",
    "read_batches",
    "xlsx_response",
]

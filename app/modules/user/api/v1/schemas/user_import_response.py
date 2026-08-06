"""导入结果的响应体。

RuoYi 回的是一段拼好的中文字符串，前端只能原样弹出来。这里回结构化的：前端要按失败条数决定
弹什么、要把明细做成可复制的列表，拿一段文本做不到。

失败明细全量回，不截断。导入的 multipart 请求体不进操作日志（文件不记），这次导入到底发生了
什么全靠响应体留痕；条数本身有 EXCEL_IMPORT_MAX_ROWS 兜着。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.modules.user.service import ImportTally


class ImportFailureResponse(BaseModel):
    """一行没导进去的原因。"""

    row: int = Field(description="Excel 里的行号，从 1 开始，表头是第 1 行")
    message: str = Field(description="失败原因")


class UserImportResponse(BaseModel):
    """导入结果。"""

    total: int = Field(description="读到的数据行总数，不含表头和空行")
    created: int = Field(description="新建的账号数")
    updated: int = Field(description="覆盖掉的已有账号数")
    failed: int = Field(description="没能导入的行数")
    failures: list[ImportFailureResponse] = Field(description="每一行失败的行号和原因")

    @classmethod
    def from_tally(cls, tally: ImportTally) -> UserImportResponse:
        return cls(
            total=tally.total,
            created=tally.created,
            updated=tally.updated,
            failed=len(tally.failures),
            failures=[
                ImportFailureResponse(row=failure.number, message=failure.message)
                for failure in tally.failures
            ],
        )

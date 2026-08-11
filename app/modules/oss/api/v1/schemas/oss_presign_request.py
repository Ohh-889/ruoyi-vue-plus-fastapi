"""申请一张直传凭证时前端要报的东西。

三个字段都只是"客户端说的"，不作数：文件名用来定后缀，大小用来提前挡明显超限的请求，
类型用来签进凭证。真实的大小和类型在确认那一步由桶给出。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.oss.constants import ORIGINAL_NAME_MAX_LENGTH
from app.modules.oss.service import PrepareUploadCommand


class OssPresignRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    original_name: str = Field(
        alias="originalName", max_length=ORIGINAL_NAME_MAX_LENGTH, description="原始文件名"
    )
    content_type: str | None = Field(
        None, alias="contentType", max_length=255, description="浏览器给出的 MIME"
    )
    size: int | None = Field(None, ge=0, description="字节数，用来提前挡超限的请求")

    def to_command(self) -> PrepareUploadCommand:
        return PrepareUploadCommand(
            original_name=self.original_name,
            content_type=self.content_type,
            size=self.size,
        )

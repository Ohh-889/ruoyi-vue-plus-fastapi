"""上传成功后回给前端的三个字段。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import serialize_long
from app.modules.oss.service import OssView


class OssUploadResponse(BaseModel):
    """对应 RuoYi SysOssUploadVo。

    **`fileName` 这里装的是原始文件名，不是对象 key**，和 RuoYi 一致（它在 Controller 里填的
    是 `oss.getOriginalName()`）。富文本编辑器和上传组件拿它当显示名，改成对象 key 的话用户会
    在附件列表里看到一串 uuid。同名字段在 `OssResponse` 里是对象 key，两处不一样是移植约束。
    """

    model_config = ConfigDict(populate_by_name=True)

    url: str
    file_name: str = Field(alias="fileName", description="原始文件名，给前端显示用")
    oss_id: str = Field(alias="ossId")

    @classmethod
    def from_view(cls, view: OssView) -> OssUploadResponse:
        return cls(
            url=view.url,
            file_name=view.original_name,
            # RuoYi 这个字段是 String，不是数字：`uploadVo.setOssId(oss.getOssId().toString())`。
            oss_id=str(serialize_long(view.id)),
        )

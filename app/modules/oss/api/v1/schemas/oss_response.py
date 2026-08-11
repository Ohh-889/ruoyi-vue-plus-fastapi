"""一条文件记录的对外表示。列表、详情和上传的响应都带它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.oss.service import OssView


class OssResponse(BaseModel):
    """一条文件记录，对应 RuoYi SysOssVo。

    私有桶的 `url` 是临时地址，两分钟后失效，前端不要存下来。

    `createByName` 是上传人的账号名（`sys_user.user_name`），由用例查用户表补上（RuoYi 那边是
    序列化时逐行翻译的）。查不到的人留空串，不留 null —— 表格组件直接渲染这一列。
    """

    model_config = ConfigDict(populate_by_name=True)

    oss_id: int | str = Field(alias="ossId")
    file_name: str = Field(alias="fileName", description="对象 key，下载和删除按它找文件")
    original_name: str = Field(alias="originalName", description="上传时的原始文件名")
    file_suffix: str = Field(alias="fileSuffix")
    url: str
    ext1: str | None = None
    service: str = Field(description="存的是哪套存储配置的名字")
    create_by: int | str | None = Field(None, alias="createBy")
    create_by_name: str = Field("", alias="createByName")
    create_time: str | None = Field(None, alias="createTime")

    @classmethod
    def from_view(cls, view: OssView) -> OssResponse:
        return cls(
            oss_id=serialize_long(view.id),
            file_name=view.file_name,
            original_name=view.original_name,
            file_suffix=view.file_suffix,
            url=view.url,
            ext1=view.ext1,
            service=view.service,
            create_by=serialize_long(view.create_by) if view.create_by is not None else None,
            create_by_name=view.create_by_name,
            create_time=format_datetime(view.created_at),
        )

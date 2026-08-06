"""一条公告的对外表示。列表、详情和写入的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.notice.service import NoticeView


class NoticeResponse(BaseModel):
    """一条公告，对应 RuoYi SysNoticeVo。

    `createByName` 是创建人的账号名，由用例查用户表补上（RuoYi 那边是序列化时翻译的）。查不到
    时是空串而不是 null：前端表格拿它直接渲染。

    列表接口也带 `noticeContent`，和 RuoYi 一致：前端的公告列表要就地预览内容。
    """

    model_config = ConfigDict(populate_by_name=True)

    notice_id: int | str = Field(alias="noticeId")
    notice_title: str = Field(alias="noticeTitle")
    notice_type: str = Field(alias="noticeType")
    notice_content: str | None = Field(None, alias="noticeContent")
    status: str
    remark: str | None = None
    create_by: int | str | None = Field(None, alias="createBy")
    create_by_name: str = Field(alias="createByName")
    create_time: str | None = Field(None, alias="createTime")

    @classmethod
    def from_view(cls, view: NoticeView) -> NoticeResponse:
        return cls(
            notice_id=serialize_long(view.id),
            notice_title=view.notice_title,
            notice_type=view.notice_type,
            notice_content=view.notice_content,
            status=view.status,
            remark=view.remark,
            create_by=serialize_long(view.create_by),
            create_by_name=view.create_by_name,
            create_time=format_datetime(view.created_at),
        )

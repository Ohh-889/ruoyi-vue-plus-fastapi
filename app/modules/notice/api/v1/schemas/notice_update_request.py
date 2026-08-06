"""修改公告的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.notice.api.v1.schemas.notice_save_request import NoticeSaveRequest


class NoticeUpdateRequest(NoticeSaveRequest):
    """新增那份加一个 id。继承是为了让两个请求体的字段一起变，分开写会漏。"""

    notice_id: int = Field(alias="noticeId", gt=0, description="公告ID")

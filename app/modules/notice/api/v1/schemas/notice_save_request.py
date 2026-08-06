"""新增公告的请求体。修改公告在它基础上加一个 id，见 `notice_update_request.py`。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.notice.constants import (
    NOTICE_CONTENT_MAX_LENGTH,
    NOTICE_TITLE_MAX_LENGTH,
    REMARK_MAX_LENGTH,
    NoticeStatus,
    NoticeType,
)
from app.modules.notice.service import NoticeDraft


class NoticeSaveRequest(BaseModel):
    """新增公告的请求体，对应 RuoYi SysNoticeBo。

    `noticeType` 是必填。RuoYi 的 Bo 上没有校验，但那一列 not null，漏传要等到 INSERT 才炸成
    一个 500。
    """

    model_config = ConfigDict(populate_by_name=True)

    notice_title: str = Field(
        alias="noticeTitle",
        min_length=1,
        max_length=NOTICE_TITLE_MAX_LENGTH,
        description="公告标题",
    )
    notice_type: NoticeType = Field(alias="noticeType", description="公告类型（1通知 2公告）")
    notice_content: str | None = Field(
        None, alias="noticeContent", max_length=NOTICE_CONTENT_MAX_LENGTH, description="公告内容"
    )
    status: NoticeStatus = Field(NoticeStatus.NORMAL, description="公告状态（0正常 1关闭）")
    remark: str | None = Field(None, max_length=REMARK_MAX_LENGTH)

    def to_draft(self) -> NoticeDraft:
        return NoticeDraft(
            notice_title=self.notice_title,
            notice_type=self.notice_type,
            notice_content=self.notice_content,
            status=self.status,
            remark=self.remark,
        )

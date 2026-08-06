"""公告列表的查询条件。"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, RuoYiPageQuery
from app.core.serialization import to_database_time
from app.modules.notice.constants import (
    CREATE_BY_NAME_MAX_LENGTH,
    NOTICE_TITLE_MAX_LENGTH,
    NoticeStatus,
    NoticeType,
)
from app.modules.notice.listing import NoticeCriteria

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {"noticeId", "noticeTitle", "noticeType", "status", "createTime"}


class NoticeListQuery(RuoYiPageQuery, RuoYiBaseQuery):
    """`GET /system/notice/list` 的筛选条件，对应 RuoYi SysNoticeBo + PageQuery。

    `createByName` 是创建人的账号名（`sys_user.user_name`），不是昵称：RuoYi 那边按它查用户
    再比对 `create_by`，列表里显示的也是这一列。
    """

    notice_title: str | None = Field(None, alias="noticeTitle", max_length=NOTICE_TITLE_MAX_LENGTH)
    notice_type: NoticeType | None = Field(None, alias="noticeType")
    status: NoticeStatus | None = None
    create_by_name: str | None = Field(
        None, alias="createByName", max_length=CREATE_BY_NAME_MAX_LENGTH, description="创建人账号"
    )

    @model_validator(mode="after")
    def _validate_query(self) -> NoticeListQuery:
        if (
            self.range_begin is not None
            and self.range_end is not None
            and self.range_begin > self.range_end
        ):
            raise ValueError("开始时间不能晚于结束时间")
        unsupported = [item.field for item in self.to_sort() if item.field not in _SORT_FIELDS]
        if unsupported:
            raise ValueError(f"不支持按 {','.join(unsupported)} 排序")
        return self

    def to_criteria(self) -> NoticeCriteria:
        return NoticeCriteria(
            notice_title=self.notice_title,
            notice_type=self.notice_type,
            status=self.status,
            create_by_name=self.create_by_name,
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )

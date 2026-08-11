"""收件箱接口的入参和出参。

**id 类字段一律序列化成 string**：雪花 id 超过 2^53，JS 的 number 装不下。前端仓库里
`NoticeId = number | string` 这个联合类型就是这个坑的痕迹，新接口不让它再猜。

**seq 类字段用 number**：它是每用户从 1 开始的计数器，一辈子到不了 2^53。这个区别必须
写在文档里，否则前端会把 seq 也当 string 然后做字符串比较（"9" > "10" 为真）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.core.pagination import RuoYiPageQuery
from app.modules.notification.constants import ActionState, Category
from app.modules.notification.inbox import CountsView, InboxItemView, SyncChange, SyncView
from app.modules.notification.listing import InboxCriteria

_SORT_FIELDS = frozenset({"publishTime", "priority", "entrySeq"})


class InboxListQuery(RuoYiPageQuery):
    """收件箱列表入参。

    **没有 user_id**：它来自 CurrentUserDep。收件箱表不带 tenant_id，user_id 这道闸是
    唯一的越权防线，所以它不能是调用方能传的东西。
    """

    category: Category | None = Field(None, description="按分类筛选")
    unread: bool | None = Field(None, description="true 只看未读，false 只看已读，不传不限")
    action_state: ActionState | None = Field(None, alias="actionState", description="处理态")
    include_dismissed: bool = Field(
        False, alias="includeDismissed", description="是否包含已从视图移除的"
    )

    @model_validator(mode="after")
    def _check_sort(self) -> InboxListQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> InboxCriteria:
        return InboxCriteria(
            category=self.category,
            unread=self.unread,
            action_state=self.action_state,
            include_dismissed=self.include_dismissed,
            sort=self.to_sort(),
        )


class SyncQuery(BaseModel):
    """两个游标。写扩散的收件箱和读扩散的全员公告是两条 feed，游标必须分开。"""

    inbox: int = Field(0, ge=0, description="上次收到的最大 change_seq")
    bcast: int = Field(0, ge=0, description="上次收到的最大公告序号")


class InboxItemResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    msg_id: int = Field(..., alias="msgId")
    entry_seq: int = Field(..., alias="entrySeq", description="插入序，列表排序用，不会变")
    change_seq: int = Field(..., alias="changeSeq", description="变更序，同步游标用")
    category: str
    intent: str
    priority: str
    title: str
    summary: str
    ref_type: str | None = Field(None, alias="refType")
    ref_id: str | None = Field(None, alias="refId")
    action: dict[str, Any] | None = None
    collapse_key: str | None = Field(None, alias="collapseKey", description="客户端按它分组展示")
    publish_time: datetime = Field(..., alias="publishTime")
    expire_time: datetime | None = Field(None, alias="expireTime")
    read_time: datetime | None = Field(None, alias="readTime")
    action_state: str = Field(..., alias="actionState")
    retracted: bool
    revision: int

    @field_serializer("msg_id")
    def _msg_id(self, value: int) -> str:
        # 雪花 id 出网关一律 string。seq 不用 —— 见模块文档
        return str(value)

    @classmethod
    def from_view(cls, view: InboxItemView) -> InboxItemResponse:
        return cls(
            msg_id=view.msg_id,
            entry_seq=view.entry_seq,
            change_seq=view.change_seq,
            category=view.category,
            intent=view.intent,
            priority=view.priority,
            title=view.title,
            summary=view.summary,
            ref_type=view.ref_type,
            ref_id=view.ref_id,
            action=view.action,
            collapse_key=view.collapse_key,
            publish_time=view.publish_time,
            expire_time=view.expire_time,
            read_time=view.read_time,
            action_state=view.action_state,
            retracted=view.retracted,
            revision=view.revision,
        )


class InboxDetailResponse(InboxItemResponse):
    body: str | None = Field(None, description="正文。列表接口不返回这个字段")


class CountsResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    unread: int = Field(..., description="未读行数，分组头上显示")
    unread_threads: int = Field(
        ..., alias="unreadThreads", description="未读会话数，★ 徽标显示这个"
    )
    pending: int = Field(..., description="待处理数")
    by_category: dict[str, int] = Field(..., alias="byCategory")

    @classmethod
    def from_view(cls, view: CountsView) -> CountsResponse:
        return cls(
            unread=view.unread,
            unread_threads=view.unread_threads,
            pending=view.pending,
            by_category=view.by_category,
        )


class SyncChangeResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    change_seq: int = Field(..., alias="changeSeq")
    op: str = Field(..., description="upsert 新条目 | patch 只更状态不改位置 | retract 移除")
    item: InboxItemResponse

    @classmethod
    def from_change(cls, change: SyncChange) -> SyncChangeResponse:
        return cls(
            change_seq=change.change_seq,
            op=change.op,
            item=InboxItemResponse.from_view(change.item),
        )


class SyncResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    changes: list[SyncChangeResponse]
    broadcasts: list[InboxItemResponse]
    inbox_cursor: int = Field(
        ...,
        alias="inboxCursor",
        description="新的收件箱游标。★ 只来自本次返回行的最大 changeSeq，"
        "服务端不单独查最新值 —— 走只读副本时那样会让客户端永久跳过中间的行",
    )
    bcast_cursor: int = Field(..., alias="bcastCursor")
    counts: CountsResponse
    truncated: bool = Field(..., description="true 表示落后太多，客户端应丢掉本地缓存全量重拉")

    @classmethod
    def from_view(cls, view: SyncView) -> SyncResponse:
        return cls(
            changes=[SyncChangeResponse.from_change(c) for c in view.changes],
            broadcasts=[InboxItemResponse.from_view(b) for b in view.broadcasts],
            inbox_cursor=view.inbox_cursor,
            bcast_cursor=view.bcast_cursor,
            counts=CountsResponse.from_view(view.counts),
            truncated=view.truncated,
        )


class MsgIdsRequest(BaseModel):
    """批量操作的入参。一次请求处理一批，不是 for 循环调单条。"""

    model_config = ConfigDict(populate_by_name=True)

    msg_ids: list[int] = Field(..., alias="msgIds", min_length=1, max_length=200)


class WriteResultResponse(BaseModel):
    """写操作回执：影响行数 + 新游标 + **权威**计数。

    客户端直接采用 counts，不自己加减 —— 两个标签页同时点已读会各减一次，而实际只改了一行。
    """

    model_config = ConfigDict(populate_by_name=True)

    affected: int
    change_seq: int = Field(..., alias="changeSeq")
    counts: CountsResponse

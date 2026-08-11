"""管理端消息接口的入参和出参。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.core.pagination import RuoYiBaseQuery, RuoYiPageQuery
from app.modules.notification.constants import (
    BODY_MAX_LENGTH,
    SUMMARY_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    AudienceKind,
    Category,
    Intent,
    MsgStatus,
)
from app.modules.notification.listing import MsgCriteria
from app.modules.notification.models import NotifyMsg
from app.modules.notification.publish import AudiencePreview, MsgDraft, RevokeImpact

_SORT_FIELDS = frozenset({"msgId", "title", "category", "status", "createTime", "publishTime"})


class AudienceRequest(BaseModel):
    """受众。kind=all 走读扩散，其余走写扩散并受人数上限约束。"""

    kind: AudienceKind = AudienceKind.USERS
    user_ids: list[int] = Field(default_factory=list, alias="userIds")
    role_ids: list[int] = Field(default_factory=list, alias="roleIds")
    dept_ids: list[int] = Field(default_factory=list, alias="deptIds")
    include_children: bool = Field(True, alias="includeChildren")

    model_config = ConfigDict(populate_by_name=True)

    @model_validator(mode="after")
    def _require_targets(self) -> AudienceRequest:
        needs = {
            AudienceKind.USERS: self.user_ids,
            AudienceKind.ROLES: self.role_ids,
            AudienceKind.DEPTS: self.dept_ids,
        }.get(self.kind)
        if needs is not None and not needs:
            raise ValueError(f"受众类型 {self.kind.value} 必须指定目标")
        return self

    def to_dict(self) -> dict:
        match self.kind:
            case AudienceKind.USERS:
                return {"kind": self.kind.value, "user_ids": self.user_ids}
            case AudienceKind.ROLES:
                return {"kind": self.kind.value, "role_ids": self.role_ids}
            case AudienceKind.DEPTS:
                return {
                    "kind": self.kind.value,
                    "dept_ids": self.dept_ids,
                    "include_children": self.include_children,
                }
            case AudienceKind.ALL:
                return {"kind": self.kind.value}


class MsgSaveRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    title: str = Field(..., min_length=1, max_length=TITLE_MAX_LENGTH)
    summary: str = Field(..., min_length=1, max_length=SUMMARY_MAX_LENGTH)
    # 列是 LONGTEXT 存得下 4GB，但接口不该收：一次请求就能把内存和带宽吃满
    body: str | None = Field(None, max_length=BODY_MAX_LENGTH)
    category: Category = Category.ANNOUNCEMENT
    intent: Intent = Intent.INFORMATIONAL
    priority: str = "normal"
    audience: AudienceRequest = Field(default_factory=AudienceRequest)
    expire_time: datetime | None = Field(None, alias="expireTime")
    collapse_key: str | None = Field(None, alias="collapseKey", max_length=200)

    def to_draft(self) -> MsgDraft:
        return MsgDraft(
            title=self.title,
            summary=self.summary,
            body=self.body,
            category=self.category,
            intent=self.intent,
            priority=self.priority,
            audience=self.audience.to_dict(),
            expire_time=self.expire_time,
            collapse_key=self.collapse_key,
        )


class PublishRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    scheduled_at: datetime | None = Field(
        None, alias="scheduledAt", description="不传就立即发布；传了就定时发布，可以改期"
    )


class ReviseRequest(MsgSaveRequest):
    """修改已发布的消息。

    expected_revision 是乐观锁：两个管理员同时改，后提交的会静默盖掉前一个，
    而两人都以为自己保存成功了。
    """

    model_config = ConfigDict(populate_by_name=True)

    expected_revision: int = Field(..., alias="expectedRevision", ge=1)
    renotify: bool = Field(
        False,
        description="重要修改：重置收件人的已读态并重走渠道。默认静默修订（改错别字不该"
        "把 5000 人再炸一遍）",
    )
    change_note: str | None = Field(None, alias="changeNote", max_length=500)


class RevokeRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)


class MsgListQuery(RuoYiPageQuery, RuoYiBaseQuery):
    title: str | None = Field(None, max_length=TITLE_MAX_LENGTH)
    category: Category | None = None
    status: MsgStatus | None = None

    @model_validator(mode="after")
    def _check_sort(self) -> MsgListQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> MsgCriteria:
        return MsgCriteria(
            title=self.title,
            category=self.category,
            status=self.status,
            created_from=self.range_begin,
            created_to=self.range_end,
            sort=self.to_sort(),
        )


class MsgResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    msg_id: int = Field(..., alias="msgId")
    category: str
    intent: str
    priority: str
    title: str
    summary: str
    body: str | None
    status: str
    revision: int
    audience: dict
    audience_size: int | None = Field(None, alias="audienceSize")
    publish_time: datetime | None = Field(None, alias="publishTime")
    expire_time: datetime | None = Field(None, alias="expireTime")
    revoke_time: datetime | None = Field(None, alias="revokeTime")
    revoke_reason: str | None = Field(None, alias="revokeReason")
    fanout_state: str = Field(..., alias="fanoutState")
    create_by: int | None = Field(None, alias="createBy")
    create_time: datetime | None = Field(None, alias="createTime")

    @field_serializer("msg_id")
    def _msg_id(self, value: int) -> str:
        return str(value)

    @classmethod
    def from_model(cls, msg: NotifyMsg) -> MsgResponse:
        return cls(
            msg_id=msg.id,
            category=msg.category,
            intent=msg.intent,
            priority=msg.priority,
            title=msg.title,
            summary=msg.summary,
            body=msg.body,
            status=msg.status,
            revision=msg.revision,
            audience=msg.audience,
            audience_size=msg.audience_size,
            publish_time=msg.publish_time,
            expire_time=msg.expire_time,
            revoke_time=msg.revoke_time,
            revoke_reason=msg.revoke_reason,
            fanout_state=msg.fanout_state,
            create_by=msg.create_by,
            create_time=msg.created_at,
        )


class AudiencePreviewResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    count: int = Field(..., description="展开人数。-1 表示全员（读扩散，不展开）")
    sample: list[str] = Field(..., description="前几个收件人 id，给界面显示「会发给这些人」")
    kind: str
    exceeds_limit: bool = Field(..., alias="exceedsLimit")
    limit: int

    @classmethod
    def from_view(cls, view: AudiencePreview) -> AudiencePreviewResponse:
        return cls(
            count=view.count,
            sample=[str(uid) for uid in view.sample],
            kind=view.kind,
            exceeds_limit=view.exceeds_limit,
            limit=view.limit,
        )


class RevokeImpactResponse(BaseModel):
    """撤回会发生什么。

    already_sent 必须原样展示给发布者：**已发出的邮件撤不回来**是物理限制，
    而这是最容易被产品忽略、也最容易变成事故的一点。
    """

    model_config = ConfigDict(populate_by_name=True)

    inbox_recipients: int = Field(..., alias="inboxRecipients")
    cancelled_deliveries: int = Field(..., alias="cancelledDeliveries")
    already_sent: dict[str, int] = Field(
        ..., alias="alreadySent", description="已经发出去的，按渠道分组。这些撤不回来"
    )

    @classmethod
    def from_view(cls, view: RevokeImpact) -> RevokeImpactResponse:
        return cls(
            inbox_recipients=view.inbox_recipients,
            cancelled_deliveries=view.cancelled_deliveries,
            already_sent=view.already_sent,
        )


class MsgStatsResponse(BaseModel):
    """一条消息发出去之后的效果。

    delivered 就是收件箱行数 —— 站内的"投递"就是那一行本身。全员公告走读扩散、没有收件箱
    行，所以那类消息这几个数都是 0，界面上要显示"全员公告不统计送达"而不是显示 0。
    """

    model_config = ConfigDict(populate_by_name=True)

    is_broadcast: bool = Field(..., alias="isBroadcast")
    delivered: int
    read: int
    actioned: int
    channels: dict[str, int] = Field(..., description="按 渠道.状态 分组，如 email.sent")

    @classmethod
    def from_view(cls, view) -> MsgStatsResponse:
        return cls(
            is_broadcast=view.is_broadcast,
            delivered=view.delivered,
            read=view.read,
            actioned=view.actioned,
            channels=view.channels,
        )


class MsgRevisionResponse(BaseModel):
    """一次修订。存的是**前值** —— 第 N 条回答"第 N 版当时长什么样"。"""

    model_config = ConfigDict(populate_by_name=True)

    revision: int
    title_before: str = Field(..., alias="titleBefore")
    summary_before: str = Field(..., alias="summaryBefore")
    change_note: str | None = Field(None, alias="changeNote")
    renotified: bool = Field(..., description="这次修改是否重新提醒了收件人")
    create_by: int | None = Field(None, alias="createBy")
    create_time: datetime | None = Field(None, alias="createTime")

    @classmethod
    def from_model(cls, row) -> MsgRevisionResponse:
        return cls(
            revision=row.revision,
            title_before=row.title_before,
            summary_before=row.summary_before,
            change_note=row.change_note,
            renotified=row.renotified,
            create_by=row.create_by,
            create_time=row.created_at,
        )


class CatalogEntryResponse(BaseModel):
    """通知目录的一行。

    从 rules.py 的注册表**生成**，不是手写清单 —— 生成的目录不会和实现脱节，
    而手写的三个月后一定有几条对不上，且没人知道哪条是对的。
    """

    model_config = ConfigDict(populate_by_name=True)

    event_type: str = Field(..., alias="eventType")
    category: str
    intent: str
    priority: str
    template: str
    channels: dict[str, list[str]] = Field(..., description="按 reason 分列的建议渠道")
    locked_channels: dict[str, list[str]] = Field(
        ..., alias="lockedChannels", description="用户关不掉的渠道"
    )

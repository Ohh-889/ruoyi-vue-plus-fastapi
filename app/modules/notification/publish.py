"""管理端：草稿 → 受众预览 → 发布 → 修订 / 撤回。

三表分离在这里兑现：内容只存在 sys_notify_msg **一行**里，所以改一条发给 5000 人的公告
是一条 UPDATE。单表模型要 UPDATE 5000 行，中间失败就是一半新一半旧。

# 修订必须分两种模式

    静默修订   改错别字、补链接      内容更新，保持已读，不重走渠道
    重新提醒   时间/地点变了、条款改   内容更新，重置未读，重走渠道

不给选择的后果：只做静默 → 会议改时间了没人知道；只做重新提醒 → 改个错别字把 5000 人
又炸一遍。默认静默，勾选"重要修改"才走第二种。

# 撤回撤不回已发出的邮件

这是物理限制，所以 `revoke_impact()` 要把"已发送 N 封邮件无法撤回"算出来给界面显示。
这是最容易被产品忽略、也最容易变成事故的一点 —— 发布者以为撤回了，敏感内容已经躺在
几千个邮箱里。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import require_current_tenant_id
from app.modules.notification.audience import AudienceResolver
from app.modules.notification.constants import (
    FANOUT_CHUNK,
    WRITE_FANOUT_LIMIT,
    AudienceKind,
    Category,
    Intent,
    MsgStatus,
    TaskKind,
)
from app.modules.notification.delivery import unsent_channels_of
from app.modules.notification.exceptions import (
    AudienceEmpty,
    AudienceTooLarge,
    ImmutableFieldChanged,
    MsgNotEditable,
    MsgNotFound,
    MsgRevisionConflict,
)
from app.modules.notification.ingest import schedule
from app.modules.notification.models import NotifyMsg, NotifyMsgRevision
from app.modules.notification.repository import (
    DeliveryRepository,
    EventRepository,
    InboxRepository,
    MsgRepository,
    TaskRepository,
)
from app.modules.notification.rules import (
    AllAudience,
    AudienceSpec,
    DeptsAudience,
    NotifyRule,
    RolesAudience,
    UsersAudience,
    rule_for,
)
from app.modules.notification.sequence import allocate_seqs
from app.modules.notification.signal import signal_inbox_changed
from app.modules.notification.snowflake import next_id

logger = structlog.get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@dataclass(frozen=True, slots=True)
class MsgDraft:
    """新建/修改公告的入参。"""

    title: str
    summary: str
    category: Category = Category.ANNOUNCEMENT
    intent: Intent = Intent.INFORMATIONAL
    priority: str = "normal"
    body: str | None = None
    audience: dict[str, Any] | None = None
    expire_time: datetime | None = None
    collapse_key: str | None = None
    action: dict[str, Any] | None = None
    ref_type: str | None = None
    ref_id: str | None = None


@dataclass(frozen=True, slots=True)
class AudiencePreview:
    """发布前预览。

    **发布前不知道要发给多少人，是这类系统最常见的事故源**，所以这个接口不是可选的。
    """

    count: int
    sample: list[int]
    kind: str
    exceeds_limit: bool
    limit: int


@dataclass(frozen=True, slots=True)
class MsgStats:
    """一条消息发出去之后的效果。"""

    is_broadcast: bool
    delivered: int
    read: int
    actioned: int
    channels: dict[str, int]


@dataclass(frozen=True, slots=True)
class RevokeImpact:
    """撤回会发生什么。界面必须把它原样展示给发布者。"""

    inbox_recipients: int
    cancelled_deliveries: int
    # 已经发出去的，撤不回来
    already_sent: dict[str, int]


def parse_audience(raw: dict[str, Any] | None) -> list[AudienceSpec]:
    """把存库的 JSON 还原成受众声明。"""
    if not raw:
        return []
    kind = AudienceKind(raw.get("kind", AudienceKind.USERS.value))
    match kind:
        case AudienceKind.USERS:
            return [UsersAudience(user_ids=list(raw.get("user_ids", [])))]
        case AudienceKind.ROLES:
            return [RolesAudience(role_ids=list(raw.get("role_ids", [])))]
        case AudienceKind.DEPTS:
            return [
                DeptsAudience(
                    dept_ids=list(raw.get("dept_ids", [])),
                    include_children=bool(raw.get("include_children", True)),
                )
            ]
        case AudienceKind.ALL:
            return [AllAudience()]


class MsgFactory:
    """事件 → 消息。规则驱动的那条路径。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._msgs = MsgRepository(session)

    async def from_event(self, event: Any) -> NotifyMsg | None:
        rule = rule_for(event.event_type)
        if rule is None:
            logger.warning("事件类型没有登记规则，不产生通知", event_type=event.event_type)
            return None
        payload = dict(event.payload)
        if rule.when is not None and not rule.when(payload):
            logger.debug("事件未通过规则前置条件", event_id=event.id)
            return None

        ref = rule.ref(payload) if rule.ref else None
        msg = NotifyMsg(
            id=next_id(),
            tenant_id=event.tenant_id,
            event_id=event.id,
            category=rule.category.value,
            intent=rule.intent.value,
            priority=rule.priority,
            title=payload.get("title", ""),
            summary=payload.get("summary", ""),
            body=payload.get("body"),
            ref_type=ref[0] if ref else None,
            ref_id=ref[1] if ref else None,
            collapse_key=rule.collapse_key(payload) if rule.collapse_key else None,
            audience={"kind": "rule", "event_type": event.event_type},
            status=MsgStatus.PUBLISHED.value,
            publish_time=_now(),
        )
        await self._msgs.add(msg)
        await schedule(
            self._session,
            kind=TaskKind.FANOUT,
            payload={"msg_id": msg.id},
            fire_at=_now(),
            dedupe_key=f"{TaskKind.FANOUT.value}:{msg.id}",
        )
        await self._session.commit()
        return msg


class PublishService:
    """公告的完整生命周期。"""

    def __init__(self, session: AsyncSession, *, audience: AudienceResolver) -> None:
        self._session = session
        self._audience = audience
        self._msgs = MsgRepository(session)
        self._inbox = InboxRepository(session)
        self._deliveries = DeliveryRepository(session)
        self._tasks = TaskRepository(session)

    # -- 草稿 --

    async def create_draft(self, draft: MsgDraft) -> NotifyMsg:
        msg = NotifyMsg(
            id=next_id(),
            tenant_id=require_current_tenant_id(),
            category=draft.category.value,
            intent=draft.intent.value,
            priority=draft.priority,
            title=draft.title,
            summary=draft.summary,
            body=draft.body,
            ref_type=draft.ref_type,
            ref_id=draft.ref_id,
            action=draft.action,
            collapse_key=draft.collapse_key,
            audience=draft.audience or {"kind": AudienceKind.USERS.value, "user_ids": []},
            expire_time=draft.expire_time,
            status=MsgStatus.DRAFT.value,
        )
        await self._msgs.add(msg)
        await self._session.commit()
        await self._session.refresh(msg)
        return msg

    async def update_draft(self, msg_id: int, draft: MsgDraft) -> NotifyMsg:
        """改草稿。**发布前修改是简单情况**，不校验已发布那套禁改字段。"""
        msg = await self._require(msg_id)
        if msg.status not in (MsgStatus.DRAFT.value, MsgStatus.SCHEDULED.value):
            raise MsgNotEditable(msg_id, msg.status, "修改草稿")
        msg.title = draft.title
        msg.summary = draft.summary
        msg.body = draft.body
        msg.category = draft.category.value
        msg.intent = draft.intent.value
        msg.priority = draft.priority
        msg.audience = draft.audience or msg.audience
        msg.expire_time = draft.expire_time
        msg.collapse_key = draft.collapse_key
        msg.action = draft.action
        await self._session.commit()
        return msg

    async def get(self, msg_id: int) -> NotifyMsg:
        """管理端看单条。和收件箱的 detail 不是一回事 —— 这条不要求你是收件人。"""
        return await self._require(msg_id)

    async def delete_draft(self, msg_id: int) -> None:
        """删草稿。**只有草稿能删** —— 已发布的走撤回，那是状态不是删除，
        历史、审计、"当时发了什么"都要留。
        """
        msg = await self._require(msg_id)
        if msg.status not in (MsgStatus.DRAFT.value, MsgStatus.SCHEDULED.value):
            raise MsgNotEditable(msg_id, msg.status, "删除")
        await self._tasks.cancel_by_prefix(f"{TaskKind.PUBLISH.value}:{msg.id}")
        await self._msgs.delete_draft(msg_id)
        await self._session.commit()

    async def stats(self, msg_id: int) -> MsgStats:
        """送达 / 已读 / 已处理 + 各外部渠道的投递状态。

        送达数就是收件箱行数 —— 站内的"投递"就是那一行本身。全员公告没有收件箱行，
        所以那类消息这里是 0，界面上要显示"全员公告不统计送达"。
        """
        msg = await self._require(msg_id)
        delivered, read, actioned = await self._inbox.delivery_stats(msg_id)
        from app.modules.notification.delivery import channel_stats_of

        return MsgStats(
            is_broadcast=msg.bcast_seq is not None,
            delivered=delivered,
            read=read,
            actioned=actioned,
            channels=await channel_stats_of(self._session, msg_id),
        )

    async def revisions(self, msg_id: int) -> list[NotifyMsgRevision]:
        """修订历史，新的在前。存的是前值，所以第 N 条回答"第 N 版当时长什么样"。"""
        await self._require(msg_id)
        return await self._msgs.revisions_of(msg_id)

    async def page(self, criteria: Any, window: Any) -> Any:
        """管理端列表。转给仓储 —— 路由不该自己去掏 service 的私有属性。"""
        return await self._msgs.page(criteria, window)

    # -- 受众预览 --

    async def preview_audience(self, msg_id: int) -> AudiencePreview:
        msg = await self._require(msg_id)
        specs, _ = await self.resolve_audience(msg)
        kind = str(msg.audience.get("kind", AudienceKind.USERS.value))

        if kind == AudienceKind.ALL.value:
            # 全员走读扩散，不展开人数。返回 -1 表示"全体"，界面显示"全部用户"
            return AudiencePreview(
                count=-1, sample=[], kind=kind, exceeds_limit=False, limit=WRITE_FANOUT_LIMIT
            )

        count = await self._audience.count(specs, tenant_id=msg.tenant_id)
        sample = await self._audience.sample(specs, tenant_id=msg.tenant_id)
        return AudiencePreview(
            count=count,
            sample=sample,
            kind=kind,
            exceeds_limit=count > WRITE_FANOUT_LIMIT,
            limit=WRITE_FANOUT_LIMIT,
        )

    # -- 发布 --

    async def publish(self, msg_id: int, *, scheduled_at: datetime | None = None) -> NotifyMsg:
        """发布或定时发布。

        定时发布靠 sys_notify_task 的 dedupe_key upsert 实现改期幂等 —— 不做的话管理员改
        3 次发布时间就排出 3 个任务，公告发 3 次。这个 bug 只出现在"改期"这条不常测的路径上。
        """
        msg = await self._require(msg_id)
        if msg.status not in (MsgStatus.DRAFT.value, MsgStatus.SCHEDULED.value):
            raise MsgNotEditable(msg_id, msg.status, "发布")

        await self._validate_audience(msg)

        if scheduled_at is not None and scheduled_at > _now():
            msg.status = MsgStatus.SCHEDULED.value
            msg.publish_time = scheduled_at.replace(tzinfo=None)
            await schedule(
                self._session,
                kind=TaskKind.PUBLISH,
                payload={"msg_id": msg.id},
                fire_at=msg.publish_time,
                # ★ msg_id 进 key，不带时间：改期就是同一个 key 的 upsert
                dedupe_key=f"{TaskKind.PUBLISH.value}:{msg.id}",
            )
            await self._session.commit()
            return msg

        return await self.publish_now(msg)

    async def publish_now(self, msg: NotifyMsg) -> NotifyMsg:
        """立即发布：定状态、给全员公告发号、排扇出任务。"""
        msg.status = MsgStatus.PUBLISHED.value
        msg.publish_time = msg.publish_time or _now()

        if str(msg.audience.get("kind")) == AudienceKind.ALL.value:
            # 读扩散：只在消息上写一个租户内单调的序号，不写任何收件箱行。
            # 收件人查询时按自己的 bcast_read_seq 水位算 —— 全员时"是否命中我"恒真，
            # 谓词消失，未读数一条便宜 SQL 就出来。
            msg.bcast_seq = await self._msgs.next_bcast_seq(msg.tenant_id)
            msg.fanout_state = "done"
            await self._session.commit()
            logger.info("全员公告已发布", msg_id=msg.id, bcast_seq=msg.bcast_seq)
            return msg

        await schedule(
            self._session,
            kind=TaskKind.FANOUT,
            payload={"msg_id": msg.id},
            fire_at=_now(),
            dedupe_key=f"{TaskKind.FANOUT.value}:{msg.id}",
        )
        await self._session.commit()
        return msg

    async def cancel_schedule(self, msg_id: int) -> NotifyMsg:
        """取消定时发布，回到草稿。"""
        msg = await self._require(msg_id)
        if msg.status != MsgStatus.SCHEDULED.value:
            raise MsgNotEditable(msg_id, msg.status, "取消定时")
        msg.status = MsgStatus.DRAFT.value
        await self._tasks.cancel_by_prefix(f"{TaskKind.PUBLISH.value}:{msg.id}")
        await self._session.commit()
        return msg

    # -- 修订 --

    async def revise(
        self,
        msg_id: int,
        draft: MsgDraft,
        *,
        expected_revision: int,
        renotify: bool,
        change_note: str | None = None,
    ) -> NotifyMsg:
        """修改已发布的消息。

        乐观锁防并发覆盖：两个管理员同时改，后提交的会静默盖掉前一个，而两人都以为自己
        保存成功了。
        """
        msg = await self._require(msg_id)
        if msg.status != MsgStatus.PUBLISHED.value:
            raise MsgNotEditable(msg_id, msg.status, "修订")
        if msg.revision != expected_revision:
            raise MsgRevisionConflict(msg_id, expected_revision, msg.revision)

        # 这几个改了意味着偏好过滤要重算：本来因为 informational 被过滤掉的人，
        # 改成 security 之后该收到吗？说不清，所以禁掉 —— 要变就撤回重发。
        if draft.category.value != msg.category:
            raise ImmutableFieldChanged("category")
        if draft.intent.value != msg.intent:
            raise ImmutableFieldChanged("intent")
        if draft.priority != msg.priority:
            raise ImmutableFieldChanged("priority")

        self._session.add(
            NotifyMsgRevision(
                id=next_id(),
                msg_id=msg.id,
                revision=msg.revision,
                # 存**前值**：当前值在 msg 上，历史链只需要每次改之前是什么
                title_before=msg.title,
                summary_before=msg.summary,
                body_before=msg.body,
                change_note=change_note,
                renotified=renotify,
            )
        )

        msg.title = draft.title
        msg.summary = draft.summary
        msg.body = draft.body
        msg.revision += 1

        await schedule(
            self._session,
            kind=TaskKind.PROPAGATE,
            payload={"msg_id": msg.id, "retracted": False, "renotify": renotify},
            fire_at=_now(),
            # revision 进 key：连续改两次要传播两次，不能被去重掉
            dedupe_key=f"{TaskKind.PROPAGATE.value}:{msg.id}:{msg.revision}",
        )
        await self._session.commit()
        logger.info("消息已修订", msg_id=msg.id, revision=msg.revision, renotify=renotify)
        return msg

    # -- 撤回 --

    async def revoke_impact(self, msg_id: int) -> RevokeImpact:
        """撤回会发生什么。界面必须原样展示 —— 已发出的邮件撤不回来是物理限制。"""
        msg = await self._require(msg_id)
        delivered, _, _ = await self._inbox.delivery_stats(msg.id)
        already = await unsent_channels_of(self._session, msg)
        pending = await self._deliveries.cancel_pending_of(msg.id)
        # 只是算数，不真取消 —— 回滚掉
        await self._session.rollback()
        return RevokeImpact(
            inbox_recipients=delivered, cancelled_deliveries=pending, already_sent=already
        )

    async def revoke(self, msg_id: int, reason: str) -> NotifyMsg:
        """撤回。状态改一行就对所有新查询生效，然后后台分块推进 change_seq。"""
        msg = await self._require(msg_id)
        if msg.status != MsgStatus.PUBLISHED.value:
            raise MsgNotEditable(msg_id, msg.status, "撤回")

        msg.status = MsgStatus.REVOKED.value
        msg.revoke_time = _now()
        msg.revoke_reason = reason
        msg.revision += 1

        # 取消还没发出去的投递。不做的话撤回之后邮件还在慢慢往外发，
        # 而已经发出去的那些是撤不回来的，能少发一封就少一封。
        cancelled = await self._deliveries.cancel_pending_of(msg.id)
        await self._tasks.cancel_by_prefix(f"{TaskKind.DELIVER.value}:{msg.id}:")

        await schedule(
            self._session,
            kind=TaskKind.PROPAGATE,
            payload={"msg_id": msg.id, "retracted": True},
            fire_at=_now(),
            dedupe_key=f"{TaskKind.PROPAGATE.value}:{msg.id}:{msg.revision}",
        )
        await self._session.commit()
        logger.info("消息已撤回", msg_id=msg.id, cancelled_deliveries=cancelled)
        return msg

    # -- 传播（后台任务调） --

    async def propagate(self, msg: NotifyMsg, *, retracted: bool) -> int:
        """给所有收件人推进 change_seq，让在线客户端下次 sync 拿到变化。

        分块跑：一条发给 5000 人的公告要推进 5000 行。修改接口立刻返回（内容已经是新的，
        任何新查询都是新的），这里是**有意接受的最终一致** —— 延迟的只是"主动告知"。
        """
        cursor: int | None = None
        total = 0
        while True:
            user_ids = await self._inbox.recipients_of(msg.id, after=cursor, limit=FANOUT_CHUNK)
            if not user_ids:
                break
            seqs = await allocate_seqs(self._session, user_ids)
            await self._inbox.bump_change_seq(msg.id, seqs, retracted=retracted)
            await self._session.commit()
            await signal_inbox_changed(seqs)
            total += len(user_ids)
            cursor = user_ids[-1]
        logger.info("传播完成", msg_id=msg.id, recipients=total, retracted=retracted)
        return total

    # -- 辅助 --

    def audience_specs(self, msg: NotifyMsg) -> list[AudienceSpec]:
        """人工公告的受众直接存在消息上。"""
        return parse_audience(msg.audience)

    async def resolve_audience(
        self, msg: NotifyMsg
    ) -> tuple[list[AudienceSpec], NotifyRule | None]:
        """后台扇出还要按业务事件重算收件人和渠道。"""
        if msg.event_id is None:
            return self.audience_specs(msg), None
        event = await EventRepository(self._session).find_by_id(msg.event_id)
        if event is None:
            raise RuntimeError(f"通知事件 {msg.event_id} 不存在")
        rule = rule_for(event.event_type)
        if rule is None:
            raise RuntimeError(f"未注册通知规则 {event.event_type}")
        return list(rule.audience(event.payload)), rule

    async def load_for_worker(self, msg_id: int) -> NotifyMsg | None:
        return await self._msgs.find_for_worker(msg_id)

    async def _require(self, msg_id: int) -> NotifyMsg:
        msg = await self._msgs.find_by_id(msg_id)
        if msg is None:
            raise MsgNotFound(msg_id)
        return msg

    async def _validate_audience(self, msg: NotifyMsg) -> None:
        """发布前的两道闸。"""
        kind = str(msg.audience.get("kind", AudienceKind.USERS.value))
        if kind == AudienceKind.ALL.value:
            return

        specs = parse_audience(msg.audience)
        count = await self._audience.count(specs, tenant_id=msg.tenant_id)
        if count == 0:
            # 发一条谁都收不到的公告不是"成功"，它只会让发布者以为通知已经发出去了
            raise AudienceEmpty
        if count > WRITE_FANOUT_LIMIT:
            raise AudienceTooLarge(count, WRITE_FANOUT_LIMIT)
        msg.audience_size = count

"""端到端：草稿 → 受众预览 → 发布 → 扇出 → 收件箱 → sync → 已读 → 修订 / 撤回。

这一组盯的是**跨组件的契约**，不是单个方法的分支。尤其是 sync 那几条 —— 游标语义错了
不会有任何报错，只会偶发丢消息。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow
from app.core.tenant import DEFAULT_TENANT_ID, tenant_scope
from app.modules.dept.repository import DeptRepository
from app.modules.notification.audience import AudienceResolver
from app.modules.notification.constants import (
    AudienceKind,
    Intent,
    MsgStatus,
    TaskKind,
    TaskState,
)
from app.modules.notification.exceptions import (
    AudienceEmpty,
    ImmutableFieldChanged,
    MsgRevisionConflict,
)
from app.modules.notification.fanout import Fanout
from app.modules.notification.inbox import InboxService
from app.modules.notification.listing import InboxCriteria
from app.modules.notification.models import NotifyMsg, NotifyMsgRevision, NotifyTask
from app.modules.notification.publish import MsgDraft, PublishService
from app.modules.notification.repository import PreferenceRepository
from app.modules.user.models import User
from app.shared.enums import Status


@pytest.fixture(autouse=True)
def tenant():
    """业务用例要租户上下文 —— create_draft 走 require_current_tenant_id。"""
    with tenant_scope(DEFAULT_TENANT_ID):
        yield


@pytest.fixture
async def users(session: AsyncSession) -> list[int]:
    session.add_all(
        [
            User(
                id=uid,
                tenant_id=DEFAULT_TENANT_ID,
                username=f"u{uid}",
                nickname=f"用户{uid}",
                password="x",
                email=f"u{uid}@example.com",
                status=Status.NORMAL,
                del_flag="0",
            )
            for uid in (1, 2, 3)
        ]
    )
    await session.commit()
    return [1, 2, 3]


@pytest.fixture
def publish(session: AsyncSession) -> PublishService:
    return PublishService(session, audience=AudienceResolver(session, DeptRepository(session)))


@pytest.fixture
def inbox(session: AsyncSession) -> InboxService:
    return InboxService(session)


def _draft(**overrides) -> MsgDraft:
    defaults = {
        "title": "系统维护通知",
        "summary": "本周六 22:00 至次日 02:00 停机维护",
        "body": "详细说明……",
        "audience": {"kind": AudienceKind.USERS.value, "user_ids": [1, 2, 3]},
    }
    return MsgDraft(**(defaults | overrides))


async def _fanout(session: AsyncSession, publish: PublishService, msg: NotifyMsg) -> int:
    """手工跑一遍扇出。生产里这一步由 taskiq 任务做，测试不起 broker。"""
    engine = Fanout(
        session,
        audience=AudienceResolver(session, DeptRepository(session)),
        preferences=PreferenceRepository(session),
    )
    return await engine.run(msg, publish.audience_specs(msg))


# ==================== 发布 ====================


async def test_publishing_queues_a_fanout_task_not_inbox_rows(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """★ 发布只排一个任务，不在请求里扇出。

    5000 人的公告在请求里扇出要几十秒，而 Python 是单线程事件循环 —— 一个不 await 的重活
    会把整个进程堵住。发布接口必须立刻返回。
    """
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)

    task = await session.scalar(select(NotifyTask).where(NotifyTask.kind == TaskKind.FANOUT.value))
    assert task is not None
    assert task.payload["msg_id"] == msg.id
    assert task.state == TaskState.PENDING.value


async def test_publishing_to_nobody_is_refused(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """受众为空不是"发布成功"。

    静默成功会让发布者以为通知已经发出去了，然后等着别人的反馈 —— 而根本没人收到。
    """
    msg = await publish.create_draft(
        _draft(audience={"kind": AudienceKind.USERS.value, "user_ids": [999]})
    )

    with pytest.raises(AudienceEmpty):
        await publish.publish(msg.id)


async def test_audience_preview_counts_before_publishing(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """发布前必须能看到"会发给多少人"—— 不知道就发布是这类系统最常见的事故源。"""
    msg = await publish.create_draft(_draft())

    preview = await publish.preview_audience(msg.id)

    assert preview.count == 3
    assert set(preview.sample) == {1, 2, 3}
    assert not preview.exceeds_limit


async def test_a_broadcast_writes_no_inbox_rows(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """★ 全员公告走读扩散：只在消息上写一个序号，收件箱一行都不写。

    写扩散全员会写爆收件箱 —— 10 万用户 × 每条公告 = 10 万行。
    """
    from app.modules.notification.models import NotifyInbox

    msg = await publish.create_draft(_draft(audience={"kind": AudienceKind.ALL.value}))
    await publish.publish(msg.id)
    await session.refresh(msg)

    assert msg.bcast_seq == 1
    assert msg.fanout_state == "done"
    assert await session.scalar(select(func.count()).select_from(NotifyInbox)) == 0


async def test_scheduling_twice_reschedules_instead_of_duplicating(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """★ 改期是幂等的。

    不做 dedupe_key upsert 的话，管理员改 3 次发布时间就排出 3 个任务，公告发 3 次 ——
    而这个 bug 只出现在"改期"这条不常测的路径上。
    """
    msg = await publish.create_draft(_draft())
    later = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=2)
    even_later = later + timedelta(hours=1)

    await publish.publish(msg.id, scheduled_at=later)
    await publish.publish(msg.id, scheduled_at=even_later)

    tasks = list(
        (
            await session.scalars(
                select(NotifyTask).where(NotifyTask.kind == TaskKind.PUBLISH.value)
            )
        ).all()
    )
    assert len(tasks) == 1
    assert tasks[0].fire_at == even_later


# ==================== 收件箱与 sync ====================


async def test_the_full_path_lands_in_the_inbox(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)

    page = await inbox.page(1, InboxCriteria(), PageWindow(current=1, size=10))

    assert page.total == 1
    assert page.records[0].title == "系统维护通知"
    # 正文不在列表里 —— 列表接口不查 body 那一列
    assert not hasattr(page.records[0], "body")


async def test_sync_returns_the_cursor_from_the_rows_it_returned(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    """★ 游标只能来自本次返回行的最大 change_seq。

    服务端单独查一次"最新 seq"的话，走只读副本时副本可能已推进到 1045 但只返回到 1040 的行
    —— 客户端把游标设成 1045 就永久跳过了中间那几条。这条测试钉住"游标 <= 已返回的最大值"。
    """
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)

    view = await inbox.sync(1, DEFAULT_TENANT_ID, inbox=0, bcast=0)

    assert len(view.changes) == 1
    assert view.inbox_cursor == max(c.change_seq for c in view.changes)


async def test_syncing_again_with_the_returned_cursor_is_empty(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    """拿返回的游标再来一次应该是空的 —— 这就是"重复推送不会重复展示"的机制。"""
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)

    first = await inbox.sync(1, DEFAULT_TENANT_ID, inbox=0, bcast=0)
    second = await inbox.sync(1, DEFAULT_TENANT_ID, inbox=first.inbox_cursor, bcast=0)

    assert second.changes == []
    # 空结果时游标原地不动，不是归零
    assert second.inbox_cursor == first.inbox_cursor


async def test_an_empty_sync_does_not_reset_the_cursor(
    session: AsyncSession, inbox: InboxService, users: list[int]
) -> None:
    """没有任何变更时游标保持调用方传进来的值。归零会让客户端把全部历史重放一遍。"""
    view = await inbox.sync(1, DEFAULT_TENANT_ID, inbox=42, bcast=7)

    assert (view.inbox_cursor, view.bcast_cursor) == (42, 7)


async def test_marking_read_advances_change_seq_but_not_entry_seq(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    """★ 两个序号的分工。

    change_seq 推进是为了让别的设备知道你标了已读；entry_seq 不动是为了列表位置不跳 ——
    合成一列的话，点一下已读这条消息就跑到列表第一位去了。
    """
    from app.modules.notification.models import NotifyInbox

    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)
    before = await session.get(NotifyInbox, {"user_id": 1, "msg_id": msg.id})
    entry_seq_before, change_seq_before = before.entry_seq, before.change_seq

    await inbox.mark_read(1, [msg.id])
    await session.refresh(before)

    assert before.entry_seq == entry_seq_before
    assert before.change_seq > change_seq_before


async def test_marking_read_is_reflected_in_the_authoritative_counts(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    """写操作回执里带权威计数 —— 客户端不自己加减。

    自己算的话，两个标签页同时点已读会各减一次，而实际只改了一行。
    """
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)

    assert (await inbox.counts(1)).unread == 1
    result = await inbox.mark_read(1, [msg.id])

    assert result.affected == 1
    assert result.counts.unread == 0


async def test_marking_read_twice_only_counts_once(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    """重复标记已读不会把未读数减成负数。

    计数器一定会在某些边界漂移，但"点两次已读"这种最平常的操作不能是其中之一。
    """
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)

    first = await inbox.mark_read(1, [msg.id])
    second = await inbox.mark_read(1, [msg.id])

    assert second.affected == 0
    assert second.counts.unread == 0
    assert second.change_seq == first.change_seq


@pytest.mark.parametrize("operation", ["read", "unread", "read_all", "dismiss"])
async def test_each_changed_row_is_returned_once_across_sync_pages(
    session: AsyncSession,
    publish: PublishService,
    inbox: InboxService,
    users: list[int],
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    """一批写入跨两页同步，第二页必须还能拿到另一条变更。"""
    ids: list[int] = []
    for _ in range(2):
        msg = await publish.create_draft(_draft())
        await publish.publish(msg.id)
        await _fanout(session, publish, msg)
        ids.append(msg.id)
        if operation == "unread":
            await inbox.mark_read(1, [msg.id])
    before = (await inbox.sync(1, DEFAULT_TENANT_ID, inbox=0, bcast=0)).inbox_cursor
    monkeypatch.setattr("app.modules.notification.inbox.SYNC_PAGE_SIZE", 1)
    requested = [*ids, ids[0], 999]

    if operation == "read":
        result = await inbox.mark_read(1, requested)
    elif operation == "unread":
        result = await inbox.mark_unread(1, requested)
    elif operation == "read_all":
        result = await inbox.mark_all_read(1)
    else:
        result = await inbox.dismiss(1, requested)
    first = await inbox.sync(1, DEFAULT_TENANT_ID, inbox=before, bcast=0)
    second = await inbox.sync(1, DEFAULT_TENANT_ID, inbox=first.inbox_cursor, bcast=0)

    assert result.affected == 2
    assert result.counts.unread == (2 if operation == "unread" else 0)
    assert (first.inbox_cursor, second.inbox_cursor) == (before + 1, before + 2)
    assert result.change_seq == second.inbox_cursor
    assert {change.item.msg_id for change in first.changes + second.changes} == set(ids)
    assert (await inbox.counts(2)).unread == 2
    if operation == "dismiss":
        assert [change.op for change in first.changes + second.changes] == ["retract", "retract"]


async def test_a_thread_stays_unread_until_the_last_visible_message_is_read(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    ids: list[int] = []
    for _ in range(2):
        msg = await publish.create_draft(_draft(collapse_key="doc:42"))
        await publish.publish(msg.id)
        await _fanout(session, publish, msg)
        ids.append(msg.id)

    partial = await inbox.mark_read(1, ids[:1])
    dismissed = await inbox.dismiss(1, ids)

    assert (partial.counts.unread, partial.counts.unread_threads) == (1, 1)
    assert dismissed.affected == 2
    assert (dismissed.counts.unread, dismissed.counts.unread_threads) == (0, 0)


async def test_unread_is_reversible(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    """用户拿"标记未读"当稍后处理。"""
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)
    await inbox.mark_read(1, [msg.id])

    result = await inbox.mark_unread(1, [msg.id])

    assert result.affected == 1
    assert result.counts.unread == 1


async def test_dismissing_an_unread_item_also_drops_the_badge(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    """移除未读条目时未读数要跟着降 —— 否则徽标的数字对应不上任何看得见的东西。"""
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)

    result = await inbox.dismiss(1, [msg.id])

    assert result.counts.unread == 0
    page = await inbox.page(1, InboxCriteria(), PageWindow(current=1, size=10))
    assert page.total == 0


async def test_detail_does_not_mark_as_read(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    """★ 看详情不等于已读。

    GET 有副作用等于不可缓存、不可重试，而且"预览"和"已读"无法区分。
    """
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)

    view, body = await inbox.detail(1, msg.id)

    assert body == "详细说明……"
    assert view.read_time is None
    assert (await inbox.counts(1)).unread == 1


# ==================== 修订与撤回 ====================


async def test_revising_bumps_revision_and_keeps_the_old_text(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """修订要留前值 —— 公告是有法律效力的东西，"我当时收到的是哪个版本"会被追究。"""
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)

    await publish.revise(
        msg.id,
        _draft(title="系统维护通知（时间调整）"),
        expected_revision=1,
        renotify=True,
        change_note="维护时间推迟一天",
    )
    await session.refresh(msg)

    assert msg.revision == 2
    assert msg.title == "系统维护通知（时间调整）"
    history = await session.scalar(select(NotifyMsgRevision))
    assert history.title_before == "系统维护通知"
    assert history.renotified is True


async def test_a_stale_revision_is_rejected(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """★ 乐观锁。

    不做的话，两个管理员同时改，后提交的会静默盖掉前一个，而两人都以为自己保存成功了。
    """
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await publish.revise(msg.id, _draft(title="第二版"), expected_revision=1, renotify=False)

    with pytest.raises(MsgRevisionConflict):
        await publish.revise(msg.id, _draft(title="第三版"), expected_revision=1, renotify=False)


async def test_changing_the_category_of_a_published_message_is_refused(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """★ 已发布的消息不许改分类/intent/优先级。

    改了意味着偏好过滤要重算：本来因为 informational 被过滤掉的人，改成 security 之后该
    收到吗？说不清，所以禁掉 —— 要变就撤回重发。
    """
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)

    with pytest.raises(ImmutableFieldChanged):
        await publish.revise(
            msg.id,
            _draft(intent=Intent.ALERTING),
            expected_revision=1,
            renotify=False,
        )


async def test_revoking_marks_the_message_and_schedules_propagation(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """撤回是状态不是删除，且要排一个传播任务让在线客户端移除它。"""
    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)

    await publish.revoke(msg.id, "发错了")
    await session.refresh(msg)

    assert msg.status == MsgStatus.REVOKED.value
    assert msg.revoke_reason == "发错了"
    task = await session.scalar(
        select(NotifyTask).where(NotifyTask.kind == TaskKind.PROPAGATE.value)
    )
    assert task is not None
    assert task.payload["retracted"] is True


async def test_propagation_marks_recipients_as_retracted(
    session: AsyncSession, publish: PublishService, inbox: InboxService, users: list[int]
) -> None:
    """传播之后收件人看到的是"已撤回"占位，不是凭空消失。

    凭空消失会让用户以为自己看错了；留个占位才能解释"你刚才看到的那条被撤回了"。
    """
    from app.modules.notification.models import NotifyInbox

    msg = await publish.create_draft(_draft())
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)
    await publish.revoke(msg.id, "发错了")

    await publish.propagate(msg, retracted=True)

    entry = await session.get(NotifyInbox, {"user_id": 1, "msg_id": msg.id})
    await session.refresh(entry)
    assert entry.retracted is True
    view = await inbox.sync(1, DEFAULT_TENANT_ID, inbox=0, bcast=0)
    assert [c.op for c in view.changes] == ["retract"]


async def test_revoking_cancels_unsent_deliveries(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """★ 撤回要拦住还没发出去的邮件。

    不做的话撤回之后邮件还在慢慢往外发 —— 而已经发出去的那些是撤不回来的，
    能少发一封就少一封。
    """
    from app.modules.notification.constants import DeliveryState
    from app.modules.notification.models import NotifyDelivery

    msg = await publish.create_draft(_draft(intent=Intent.ACTIONABLE))
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)
    assert await session.scalar(select(func.count()).select_from(NotifyDelivery)) == 3

    await publish.revoke(msg.id, "发错了")

    states = set((await session.scalars(select(NotifyDelivery.state))).all())
    assert states == {DeliveryState.CANCELLED.value}


async def test_revoke_impact_reports_what_cannot_be_taken_back(
    session: AsyncSession, publish: PublishService, users: list[int]
) -> None:
    """撤回前要能算出"已发送的邮件撤不回来"。

    这是最容易被产品忽略、也最容易变成事故的一点：发布者以为撤回了，而敏感内容已经躺在
    几千个邮箱里。
    """
    from app.modules.notification.models import NotifyDelivery
    from app.modules.notification.repository import DeliveryRepository

    msg = await publish.create_draft(_draft(intent=Intent.ACTIONABLE))
    await publish.publish(msg.id)
    await _fanout(session, publish, msg)
    # 假装其中一封已经发出去了
    delivery_id = await session.scalar(select(NotifyDelivery.id))
    await DeliveryRepository(session).mark_sent(delivery_id, "<msg-id@example.com>")
    await session.commit()

    impact = await publish.revoke_impact(msg.id)

    assert impact.inbox_recipients == 3
    assert impact.already_sent == {"email": 1}

"""偏好矩阵、处理态回写、统计与修订历史。

这几块之前是**死代码** —— repository 里写了方法但没有任何调用者。补接口的同时补测试，
免得下次又只剩方法没有出口。
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import DEFAULT_TENANT_ID, tenant_scope
from app.modules.dept.repository import DeptRepository
from app.modules.notification.audience import AudienceResolver
from app.modules.notification.constants import (
    ActionState,
    AudienceKind,
    Channel,
    Intent,
    PreferenceState,
)
from app.modules.notification.exceptions import PreferenceLocked
from app.modules.notification.fanout import Fanout
from app.modules.notification.inbox import InboxService
from app.modules.notification.models import NotifyCursor, NotifyInbox, NotifyMsg
from app.modules.notification.preference import PreferenceService
from app.modules.notification.publish import MsgDraft, PublishService
from app.modules.notification.repository import PreferenceRepository
from app.modules.notification.resolve import resolve_action
from app.modules.user.models import User
from app.shared.enums import Status


@pytest.fixture(autouse=True)
def tenant():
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
            for uid in (1, 2)
        ]
    )
    await session.commit()
    return [1, 2]


# ==================== 偏好 ====================


async def test_the_matrix_is_complete_even_with_nothing_stored(
    session: AsyncSession, users: list[int]
) -> None:
    """★ 一条覆盖都没有时也要返回完整矩阵。

    存储是稀疏的，但界面要画整张表。让前端拿默认值自己合并的话，默认值就有了两份定义 ——
    后端改了前端不跟着改就对不上，而且谁都不知道对不上。
    """
    cells = await PreferenceService(session).matrix(1)

    assert cells, "空存储也必须返回完整矩阵"
    # 站内不出现在偏好里：它是唯一真相、恒定写入，摆个关不掉的开关只会让人以为能关
    assert all(c.channel != Channel.INAPP.value for c in cells)
    assert {c.intent for c in cells} == {i.value for i in Intent}


async def test_a_users_override_shows_up_in_the_matrix(
    session: AsyncSession, users: list[int]
) -> None:
    await PreferenceRepository(session).put(
        1, Intent.ACTIONABLE.value, Channel.EMAIL.value, PreferenceState.OFF.value
    )
    await session.commit()

    cells = await PreferenceService(session).matrix(1)

    cell = next(
        c for c in cells if c.intent == Intent.ACTIONABLE.value and c.channel == Channel.EMAIL.value
    )
    assert cell.state == PreferenceState.OFF.value
    assert cell.locked is False


async def test_a_locked_cell_reports_the_system_value_not_the_users(
    session: AsyncSession, users: list[int]
) -> None:
    """★ 锁定项永远显示系统值。

    库里即使有一条旧的覆盖（策略收紧之前留下的），也不能显示成"已关闭"—— 那会让用户以为
    自己关掉了一个其实关不掉的渠道。
    """
    await PreferenceRepository(session).put(
        1, Intent.TRANSACTIONAL.value, Channel.EMAIL.value, PreferenceState.OFF.value
    )
    await session.commit()

    cells = await PreferenceService(session).matrix(1)

    cell = next(
        c
        for c in cells
        if c.intent == Intent.TRANSACTIONAL.value and c.channel == Channel.EMAIL.value
    )
    assert cell.locked is True
    assert cell.state == PreferenceState.ON.value


async def test_turning_off_a_locked_channel_is_refused(
    session: AsyncSession, users: list[int]
) -> None:
    """★ 服务端也要挡。只靠前端置灰的话，直接调接口就绕过去了。"""
    service = PreferenceService(session)

    with pytest.raises(PreferenceLocked):
        await service.put(1, Intent.TRANSACTIONAL, Channel.EMAIL, PreferenceState.OFF)


async def test_inapp_cannot_be_configured(session: AsyncSession, users: list[int]) -> None:
    """站内不可配置：它是唯一真相，已读态得有地方存。"""
    with pytest.raises(PreferenceLocked):
        await PreferenceService(session).put(
            1, Intent.INFORMATIONAL, Channel.INAPP, PreferenceState.OFF
        )


async def test_putting_returns_the_whole_matrix(session: AsyncSession, users: list[int]) -> None:
    """改完直接把整张表回给前端，省掉再拉一次。"""
    cells = await PreferenceService(session).put(
        1, Intent.INFORMATIONAL, Channel.EMAIL, PreferenceState.DIGEST
    )

    cell = next(
        c
        for c in cells
        if c.intent == Intent.INFORMATIONAL.value and c.channel == Channel.EMAIL.value
    )
    assert cell.state == PreferenceState.DIGEST.value


# ==================== 处理态回写 ====================


@pytest.fixture
async def actionable(session: AsyncSession, users: list[int]) -> NotifyMsg:
    """一条带 action 的待办，已经扇出给两个人。"""
    return await _send_actionable(session, users)


async def _send_actionable(session: AsyncSession, users: list[int]) -> NotifyMsg:
    pub = PublishService(session, audience=AudienceResolver(session, DeptRepository(session)))
    msg = await pub.create_draft(
        MsgDraft(
            title="合同待审批",
            summary="请在今天内处理",
            intent=Intent.ACTIONABLE,
            audience={"kind": AudienceKind.USERS.value, "user_ids": users},
            action={"kind": "navigate", "label": "去审批", "target": "/flow/1"},
            ref_type="flow",
            ref_id="1",
        )
    )
    await pub.publish(msg.id)
    await Fanout(
        session,
        audience=AudienceResolver(session, DeptRepository(session)),
        preferences=PreferenceRepository(session),
    ).run(msg, pub.audience_specs(msg))
    return msg


async def test_the_business_domain_resolves_by_object_coordinates(
    session: AsyncSession, actionable, users: list[int]
) -> None:
    """★ 按 (ref_type, ref_id) 回写，不按 msg_id。

    依赖方向必须单向：通知模块认识业务对象的坐标，业务域只知道自己的坐标。让审批服务去记
    "我当时产生了哪条通知"，等于把通知的主键泄漏进业务表 —— 而一个业务对象可能产生多条
    通知（提醒、催办、超时告警），业务域没理由维护那张对照表。
    """
    affected = await resolve_action(session, ref_type="flow", ref_id="1")
    await session.commit()

    assert affected == 2
    for uid in users:
        entry = await session.get(NotifyInbox, {"user_id": uid, "msg_id": actionable.id})
        await session.refresh(entry)
        assert entry.action_state == ActionState.DONE.value


async def test_resolving_does_not_touch_the_read_state(
    session: AsyncSession, actionable, users: list[int]
) -> None:
    """★ 处理态和已读态正交。

    在审批系统里直接批了，通知从没被点开过 —— 这时它是"已处理 + 未读"，那是合法状态。
    强行标成已读会让未读数不准，不标又会让它永远挂着。
    """
    await resolve_action(session, ref_type="flow", ref_id="1")
    await session.commit()

    entry = await session.get(NotifyInbox, {"user_id": 1, "msg_id": actionable.id})
    await session.refresh(entry)
    assert entry.action_state == ActionState.DONE.value
    assert entry.read_time is None
    assert (await InboxService(session).counts(1)).unread == 1


async def test_resolving_drops_the_pending_count(
    session: AsyncSession, actionable, users: list[int]
) -> None:
    """待办数要跟着降，否则面板上"N 项待处理"永远不清零。"""
    assert (await session.get(NotifyCursor, 1)).pending_count == 1

    await resolve_action(session, ref_type="flow", ref_id="1")
    await session.commit()

    cursor = await session.get(NotifyCursor, 1)
    await session.refresh(cursor)
    assert cursor.pending_count == 0


async def test_resolving_a_reminder_and_original_counts_each_pending_row(
    session: AsyncSession, actionable: NotifyMsg, users: list[int]
) -> None:
    """同一审批有两条提醒，只有第一个用户收到第二条。"""
    await _send_actionable(session, [1])

    affected = await resolve_action(session, ref_type="flow", ref_id="1")
    await session.commit()

    assert affected == 2
    for uid in users:
        view = await InboxService(session).sync(uid, DEFAULT_TENANT_ID, inbox=0, bcast=0)
        assert view.counts.pending == 0
        assert [c.change_seq for c in view.changes] == ([3, 4] if uid == 1 else [2])
        assert all(c.item.action_state == ActionState.DONE for c in view.changes)


async def test_resolving_twice_does_not_go_negative(
    session: AsyncSession, actionable, users: list[int]
) -> None:
    """★ 重复回写不会把待办数减成负数。

    业务侧重试、消息队列的 at-least-once 都会让它被调用两次 —— 只挑 pending 的行处理
    就自然幂等了。
    """
    await resolve_action(session, ref_type="flow", ref_id="1")
    await session.commit()
    second = await resolve_action(session, ref_type="flow", ref_id="1")
    await session.commit()

    assert second == 0
    cursor = await session.get(NotifyCursor, 1)
    await session.refresh(cursor)
    assert cursor.pending_count == 0


async def test_resolving_advances_change_seq(
    session: AsyncSession, actionable, users: list[int]
) -> None:
    """处理态变了要推进 change_seq，否则用户其他设备上那个"去处理"按钮不会消失。"""
    before = await session.get(NotifyInbox, {"user_id": 1, "msg_id": actionable.id})
    old = before.change_seq

    await resolve_action(session, ref_type="flow", ref_id="1")
    await session.commit()
    await session.refresh(before)

    assert before.change_seq > old
    assert before.entry_seq != before.change_seq  # 位置不变，只是状态变了


async def test_an_object_with_no_notifications_is_not_an_error(
    session: AsyncSession, users: list[int]
) -> None:
    """业务对象没产生过通知是正常的（规则没配、受众为空、通知模块后接的）。

    抛异常的话会让业务方的写入路径挂在通知模块上 —— 审批批不了，就因为没有通知要更新。
    """
    assert await resolve_action(session, ref_type="flow", ref_id="不存在") == 0


async def test_only_done_or_cancelled_can_be_written_back(
    session: AsyncSession, actionable
) -> None:
    """回写只能是终态。把待办改回 pending 没有业务含义，只会让计数器对不上。"""
    with pytest.raises(ValueError, match="done 或 cancelled"):
        await resolve_action(session, ref_type="flow", ref_id="1", state=ActionState.PENDING)


# ==================== 统计与修订历史 ====================


async def test_stats_counts_inbox_rows_as_delivered(
    session: AsyncSession, actionable, users: list[int]
) -> None:
    """送达数就是收件箱行数 —— 站内的"投递"就是那一行本身。"""
    pub = PublishService(session, audience=AudienceResolver(session, DeptRepository(session)))

    stats = await pub.stats(actionable.id)

    assert stats.is_broadcast is False
    assert stats.delivered == 2
    assert stats.read == 0
    # actionable 默认走邮件，所以应该排了 2 条待发投递
    assert stats.channels.get("email.pending") == 2


async def test_a_broadcast_reports_itself_as_such(session: AsyncSession, users: list[int]) -> None:
    """★ 全员公告没有收件箱行，统计全是 0。

    界面要靠 isBroadcast 显示"全员公告不统计送达"，而不是显示一个误导人的 0。
    """
    pub = PublishService(session, audience=AudienceResolver(session, DeptRepository(session)))
    msg = await pub.create_draft(
        MsgDraft(title="全员通知", summary="x", audience={"kind": AudienceKind.ALL.value})
    )
    await pub.publish(msg.id)

    stats = await pub.stats(msg.id)

    assert stats.is_broadcast is True
    assert stats.delivered == 0


async def test_revisions_come_back_newest_first(session: AsyncSession, users: list[int]) -> None:
    """修订历史存的是**前值**：第 N 条回答"第 N 版当时长什么样"。"""
    pub = PublishService(session, audience=AudienceResolver(session, DeptRepository(session)))
    msg = await pub.create_draft(
        MsgDraft(
            title="第一版",
            summary="s1",
            audience={"kind": AudienceKind.USERS.value, "user_ids": users},
        )
    )
    await pub.publish(msg.id)
    await pub.revise(
        msg.id,
        MsgDraft(title="第二版", summary="s2"),
        expected_revision=1,
        renotify=False,
    )
    await pub.revise(
        msg.id,
        MsgDraft(title="第三版", summary="s3"),
        expected_revision=2,
        renotify=True,
    )

    rows = await pub.revisions(msg.id)

    assert [r.revision for r in rows] == [2, 1]
    assert [r.title_before for r in rows] == ["第二版", "第一版"]
    assert [r.renotified for r in rows] == [True, False]


async def test_a_published_message_cannot_be_deleted(session: AsyncSession, actionable) -> None:
    """★ 只有草稿能删。已发布的走撤回 —— 那是状态不是删除，历史和审计都要留。"""
    from app.modules.notification.exceptions import MsgNotEditable

    pub = PublishService(session, audience=AudienceResolver(session, DeptRepository(session)))

    with pytest.raises(MsgNotEditable):
        await pub.delete_draft(actionable.id)


async def test_a_draft_can_be_deleted(session: AsyncSession, users: list[int]) -> None:
    from app.modules.notification.models import NotifyMsg

    pub = PublishService(session, audience=AudienceResolver(session, DeptRepository(session)))
    msg = await pub.create_draft(MsgDraft(title="草稿", summary="x"))

    await pub.delete_draft(msg.id)

    assert await session.scalar(select(NotifyMsg).where(NotifyMsg.id == msg.id)) is None

"""扇出的四条性质：幂等、可续跑、计数器正确、推送晚于提交。

每条对应一个具体机制，改动破坏其中任何一条都会让对应用例变红。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import DEFAULT_TENANT_ID
from app.modules.dept.repository import DeptRepository
from app.modules.notification.audience import AudienceResolver
from app.modules.notification.constants import (
    ActionState,
    Category,
    Intent,
    MsgStatus,
    Reason,
)
from app.modules.notification.fanout import Fanout
from app.modules.notification.models import NotifyCursor, NotifyDelivery, NotifyInbox, NotifyMsg
from app.modules.notification.repository import PreferenceRepository
from app.modules.notification.rules import UsersAudience
from app.modules.notification.snowflake import next_id
from app.modules.user.models import User
from app.shared.enums import Status


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@pytest.fixture
async def users(session: AsyncSession) -> list[int]:
    """三个在册用户 + 一个停用的。停用的不该收到任何通知。"""
    rows = [
        User(
            id=uid,
            tenant_id=DEFAULT_TENANT_ID,
            username=f"u{uid}",
            nickname=f"用户{uid}",
            password="x",
            # 显式给 status 和 del_flag：default= 只在 INSERT 时生效，而"停用的不该收到"
            # 这条正是要拿一个非默认值来验
            status=Status.NORMAL if uid != 4 else Status.DISABLED,
            del_flag="0",
        )
        for uid in (1, 2, 3, 4)
    ]
    session.add_all(rows)
    await session.commit()
    return [1, 2, 3]


@pytest.fixture
def fanout(session: AsyncSession) -> Fanout:
    return Fanout(
        session,
        audience=AudienceResolver(session, DeptRepository(session)),
        preferences=PreferenceRepository(session),
    )


async def _make_msg(session: AsyncSession, **overrides) -> NotifyMsg:
    defaults = {
        "id": next_id(),
        "tenant_id": DEFAULT_TENANT_ID,
        "category": Category.ANNOUNCEMENT.value,
        "intent": Intent.INFORMATIONAL.value,
        "priority": "normal",
        "title": "维护通知",
        "summary": "今晚 22:00 停机维护",
        "audience": {"kind": "users", "user_ids": [1, 2, 3]},
        "status": MsgStatus.PUBLISHED.value,
        "publish_time": _now(),
    }
    msg = NotifyMsg(**(defaults | overrides))
    session.add(msg)
    await session.commit()
    # 必须回读：revision / fanout_state 是服务端默认值，MySQL 不支持 INSERT ... RETURNING，
    # 写完这几列在实例上还是未加载状态，直接读会触发惰性加载并抛 MissingGreenlet。
    # conftest 关掉了 sqlite 的 insert_returning，所以这个坑在测试里也现形（这是刻意的）。
    await session.refresh(msg)
    return msg


async def test_every_recipient_gets_one_row(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    msg = await _make_msg(session)

    written = await fanout.run(msg, [UsersAudience(user_ids=users, reason=Reason.BROADCAST)])

    assert written == 3
    rows = list((await session.scalars(select(NotifyInbox).order_by(NotifyInbox.user_id))).all())
    assert [r.user_id for r in rows] == [1, 2, 3]
    # 插入时两个序号相同；之后 change_seq 会被变更推进，entry_seq 永不变
    assert all(r.entry_seq == r.change_seq for r in rows)
    # 冗余字段要跟着消息走，否则列表查询得 join 回去
    assert {r.category for r in rows} == {Category.ANNOUNCEMENT.value}


async def test_a_disabled_user_is_not_a_recipient(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """点名给停用账号也不发。

    受众声明是"发给这些人"，不是"往这些 id 上写行"—— 停用账号收到通知没有意义，
    而它会让未读数统计里多出一批永远不会被读的行。
    """
    msg = await _make_msg(session)

    await fanout.run(msg, [UsersAudience(user_ids=[1, 4], reason=Reason.DIRECT)])

    assert set((await session.scalars(select(NotifyInbox.user_id))).all()) == {1}


async def test_running_it_twice_writes_nothing_new(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """★ 幂等：PRIMARY KEY (user_id, msg_id) + ON DUPLICATE KEY 空操作。

    这条性质是崩溃恢复的全部依据 —— 有了它，"从 fanout_cursor 接着来"就不需要任何补偿。
    换成先查后插会让这里变成 6 行。
    """
    msg = await _make_msg(session)
    specs = [UsersAudience(user_ids=users, reason=Reason.BROADCAST)]

    await fanout.run(msg, specs)
    msg.fanout_cursor = None  # 模拟从头重跑
    second = await fanout.run(msg, specs)

    assert second == 0
    assert await session.scalar(select(func.count()).select_from(NotifyInbox)) == 3
    cursors = (await session.scalars(select(NotifyCursor))).all()
    assert all((c.next_seq, c.unread_count, c.unread_thread_count) == (2, 1, 1) for c in cursors)


async def test_replaying_a_partial_chunk_only_counts_new_recipients(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """重跑的块里有新旧收件人，不能用整块的插入行数给所有人加计数。"""
    from app.modules.notification.inbox import InboxService

    msg = await _make_msg(
        session,
        intent=Intent.ACTIONABLE.value,
        action={"kind": "navigate", "label": "去审批", "target": "/flow/1"},
    )
    await fanout.run(msg, [UsersAudience(user_ids=[1], reason=Reason.ASSIGNED)])
    await InboxService(session).mark_read(1, [msg.id])
    msg.fanout_cursor = None

    written = await fanout.run(msg, [UsersAudience(user_ids=users, reason=Reason.ASSIGNED)])

    assert written == 2
    cursors = (await session.scalars(select(NotifyCursor).order_by(NotifyCursor.user_id))).all()
    assert [
        (c.next_seq, c.unread_count, c.unread_thread_count, c.pending_count) for c in cursors
    ] == [
        (3, 0, 0, 1),
        (2, 1, 1, 1),
        (2, 1, 1, 1),
    ]
    assert await session.scalar(select(func.count()).select_from(NotifyDelivery)) == 3


async def test_it_resumes_from_the_cursor(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """★ 可续跑：设了游标就只处理它之后的人。

    崩在第二块时，重跑不会把第一块的人再走一遍受众解析和取号。
    """
    msg = await _make_msg(session)
    msg.fanout_cursor = 1  # 假装 user 1 已经写过了

    written = await fanout.run(msg, [UsersAudience(user_ids=users, reason=Reason.BROADCAST)])

    assert written == 2
    assert set((await session.scalars(select(NotifyInbox.user_id))).all()) == {2, 3}


async def test_both_unread_counters_go_up(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """没有 collapse_key 时行数和会话数一起加，不付额外查询的成本。"""
    msg = await _make_msg(session)

    await fanout.run(msg, [UsersAudience(user_ids=users, reason=Reason.BROADCAST)])

    cursors = list((await session.scalars(select(NotifyCursor))).all())
    assert all(c.unread_count == 1 and c.unread_thread_count == 1 for c in cursors)


async def test_a_second_message_in_the_same_thread_adds_a_row_not_a_thread(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """★ 徽标数的是会话不是行。

    一篇文档被评论两次 = 2 行 / 1 个会话。徽标显示 2 的话，面板里按 collapse_key 分组只有
    1 组，用户会找另一条去哪了。
    """
    first = await _make_msg(session, collapse_key="doc:42")
    await fanout.run(first, [UsersAudience(user_ids=[1], reason=Reason.DIRECT)])

    second = await _make_msg(session, collapse_key="doc:42")
    await fanout.run(second, [UsersAudience(user_ids=[1], reason=Reason.DIRECT)])

    cursor = await session.get(NotifyCursor, 1)
    assert (cursor.unread_count, cursor.unread_thread_count) == (2, 1)


async def test_an_actionable_message_lands_as_pending(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """带 action 的消息落成待处理，并计入 pending_count。

    处理态和已读态是正交的：这条现在是"未读 + 待处理"，用户在业务系统里直接办完之后
    会变成"未读 + 已处理"—— 那是合法状态，不是 bug。
    """
    msg = await _make_msg(
        session,
        intent=Intent.ACTIONABLE.value,
        action={"kind": "navigate", "label": "去审批", "target": "/flow/1"},
    )

    await fanout.run(msg, [UsersAudience(user_ids=[1], reason=Reason.ASSIGNED)])

    entry = await session.get(NotifyInbox, {"user_id": 1, "msg_id": msg.id})
    assert entry.action_state == ActionState.PENDING.value
    assert (await session.get(NotifyCursor, 1)).pending_count == 1


async def test_informational_does_not_queue_email_by_default(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """默认矩阵里 informational 的邮件是关的，所以不该排投递。

    这条守着"默认别太吵"：把 informational 的邮件默认打开，用户第一周就会把整个通知关掉。
    """
    msg = await _make_msg(session)

    await fanout.run(msg, [UsersAudience(user_ids=users, reason=Reason.BROADCAST)])

    assert await session.scalar(select(func.count()).select_from(NotifyDelivery)) == 0


async def test_actionable_queues_email(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """actionable 的邮件默认开着 —— 待办漏掉的代价比多一封邮件大。"""
    msg = await _make_msg(session, intent=Intent.ACTIONABLE.value)

    await fanout.run(msg, [UsersAudience(user_ids=[1], reason=Reason.ASSIGNED)])

    rows = list((await session.scalars(select(NotifyDelivery))).all())
    assert [r.channel for r in rows] == ["email"]
    # revision 要跟着消息走：修订后「重新提醒」靠它区分出这是新一轮投递
    assert rows[0].revision == msg.revision


async def test_a_user_can_turn_email_off(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """用户偏好只能收窄。"""
    await PreferenceRepository(session).put(1, Intent.ACTIONABLE.value, "email", "off")
    await session.commit()
    msg = await _make_msg(session, intent=Intent.ACTIONABLE.value)

    await fanout.run(msg, [UsersAudience(user_ids=[1], reason=Reason.ASSIGNED)])

    assert await session.scalar(select(func.count()).select_from(NotifyDelivery)) == 0


async def test_transactional_email_cannot_be_turned_off(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """★ 系统策略压过用户偏好。

    transactional 的邮件在 LOCKED_CHANNELS 里，用户关不掉 —— 支付结果、密码被改这类消息
    不能因为用户嫌吵就不送。哪些渠道不可关是**服务端**说的，前端只负责把开关置灰。
    """
    await PreferenceRepository(session).put(1, Intent.TRANSACTIONAL.value, "email", "off")
    await session.commit()
    msg = await _make_msg(session, intent=Intent.TRANSACTIONAL.value)

    await fanout.run(msg, [UsersAudience(user_ids=[1], reason=Reason.DIRECT)])

    assert await session.scalar(select(func.count()).select_from(NotifyDelivery)) == 1


async def test_fanout_is_marked_done(
    session: AsyncSession, fanout: Fanout, users: list[int]
) -> None:
    """跑完要落 fanout_state=done，否则清扫任务会一直把它当未完成的捡起来。"""
    msg = await _make_msg(session)

    await fanout.run(msg, [UsersAudience(user_ids=users, reason=Reason.BROADCAST)])

    # refresh 而不是 session.get：finish_fanout 走的是 Core UPDATE，它不会刷新已经在
    # 身份映射里的 ORM 实例，get 拿回来的还是旧值。
    await session.refresh(msg)
    assert msg.fanout_state == "done"

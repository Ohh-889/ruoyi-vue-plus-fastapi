"""从发布到投递，跨会话验证 relay、任务处理器和邮件适配器之间的契约。"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import get_settings
from app.core.taskqueue import handlers
from app.core.taskqueue.relay import TaskRelay
from app.core.tenant import DEFAULT_TENANT_ID, tenant_scope
from app.infra.mail import MailConfigError, MailDeliveryError, Mailer
from app.main import app
from app.modules.notification import emit, rules
from app.modules.notification.constants import (
    Category,
    Channel,
    DeliveryState,
    Intent,
    TaskKind,
    TaskState,
)
from app.modules.notification.maintenance import ensure_periodic_tasks
from app.modules.notification.manifest import MANIFEST
from app.modules.notification.models import NotifyDelivery, NotifyTask
from app.modules.notification.publish import MsgDraft
from app.modules.notification.rules import NotifyRule, UsersAudience
from app.modules.notification.wiring import build_publish_service
from app.modules.user.models import User
from app.shared.enums import Status


def test_notification_endpoints_require_the_runtime(v1_prefix: str) -> None:
    # 路由在 import 时已装配，关闭通知的进程不应该暴露任何通知端点。
    assert not any(path.startswith(f"{v1_prefix}/notification/") for path in app.openapi()["paths"])
    assert MANIFEST.router_enabled(get_settings().model_copy(update={"notify_enabled": True}))


@pytest.fixture
def relay(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> TaskRelay:
    """只替换 Redis 传输，每个处理器仍然打开自己的会话。"""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(handlers, "get_session_factory", lambda: factory)
    for handler in handlers.HANDLERS.values():
        monkeypatch.setattr(handler, "kiq", handler)
    return TaskRelay(factory, instance_id="test")


@pytest.fixture
def send(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """覆盖邮件发送边界，避免连接外部 SMTP。"""
    mocked = AsyncMock(return_value="<test@example.org>")
    monkeypatch.setattr(Mailer, "send", mocked)
    return mocked


@pytest.fixture
async def recipient(session: AsyncSession) -> User:
    user = User(
        id=1, tenant_id=DEFAULT_TENANT_ID, username="u1", nickname="用户", email="u@example.org"
    )
    session.add(user)
    await session.commit()
    return user


async def _publish(session: AsyncSession, user_id: int) -> int:
    service = build_publish_service(session)
    with tenant_scope(DEFAULT_TENANT_ID):
        msg = await service.create_draft(
            MsgDraft(
                title="请确认",
                summary="金额 < 10 & 已登记",
                intent=Intent.ACTIONABLE,
                audience={"kind": "users", "user_ids": [user_id]},
            )
        )
        await service.publish(msg.id)
        return msg.id


async def test_mail_runs_after_fanout_and_broker_replay_does_not_resend(
    session: AsyncSession, recipient: User, relay: TaskRelay, send: AsyncMock
) -> None:
    await _publish(session, recipient.id)
    assert await relay._tick() == 1
    send.assert_not_awaited()

    assert await relay._tick() == 1
    task = (
        await session.scalars(select(NotifyTask).where(NotifyTask.kind == TaskKind.DELIVER))
    ).one()
    row = (await session.scalars(select(NotifyDelivery))).one()
    assert (row.state, row.provider_id, row.attempts) == (
        DeliveryState.SENT,
        "<test@example.org>",
        1,
    )
    assert task.state == TaskState.DONE
    await handlers.deliver(task.id)

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.kwargs["to"] == [recipient.email]
    assert "金额 &lt; 10 &amp; 已登记" in send.await_args.kwargs["html"]
    assert "金额 < 10 & 已登记" in send.await_args.kwargs["text"]


async def test_only_due_failures_retry_and_stop_at_the_limit(
    session: AsyncSession,
    recipient: User,
    relay: TaskRelay,
    send: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    retry_at = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1)
    monkeypatch.setattr(
        "app.modules.notification.delivery.next_retry_at", lambda attempts: retry_at
    )
    send.side_effect = MailDeliveryError("SMTP 暂不可用")
    await _publish(session, recipient.id)
    await relay._tick()
    await session.execute(update(NotifyDelivery).values(max_attempts=2))
    await session.commit()
    await relay._tick()
    row = (await session.scalars(select(NotifyDelivery))).one()

    assert row.state == DeliveryState.FAILED
    assert row.attempts == 1
    assert row.next_retry_at == retry_at
    assert await relay._tick() == 0

    row.next_retry_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)
    await session.commit()
    assert await relay._tick() == 1
    await session.refresh(row)

    assert (row.state, row.attempts) == (DeliveryState.DEAD, 2)
    assert await relay._tick() == 0
    assert send.await_count == 2


async def test_disabled_mail_is_not_retried(
    session: AsyncSession, recipient: User, relay: TaskRelay, send: AsyncMock
) -> None:
    send.side_effect = MailConfigError("邮件未启用")
    await _publish(session, recipient.id)
    await relay._tick()
    await relay._tick()

    assert await session.scalar(select(NotifyDelivery.state)) == DeliveryState.CANCELLED
    assert await relay._tick() == 0


async def test_account_disabled_after_fanout_no_longer_receives_mail(
    session: AsyncSession, recipient: User, relay: TaskRelay, send: AsyncMock
) -> None:
    await _publish(session, recipient.id)
    await relay._tick()
    recipient.status = Status.DISABLED
    await session.commit()
    await relay._tick()

    send.assert_not_awaited()
    assert await session.scalar(select(NotifyDelivery.state)) == DeliveryState.DEAD


async def test_revoke_only_cancels_its_own_queued_mail(
    session: AsyncSession,
    recipient: User,
    relay: TaskRelay,
    send: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 两条邮件都已入队但都未执行，撤回其中一条后模拟队列继续消费两条旧指令。
    queued = AsyncMock()
    monkeypatch.setattr(handlers.deliver, "kiq", queued)
    revoked = await _publish(session, recipient.id)
    kept = await _publish(session, recipient.id)
    await relay._tick()
    assert await relay._tick() == 2
    with tenant_scope(DEFAULT_TENANT_ID):
        await build_publish_service(session).revoke(revoked, "发错了")
    for call in queued.await_args_list:
        await handlers.deliver(*call.args)

    send.assert_awaited_once()
    rows = await session.execute(select(NotifyDelivery.msg_id, NotifyDelivery.state))
    assert {mid: state for mid, state in rows} == {
        revoked: DeliveryState.CANCELLED,
        kept: DeliveryState.SENT,
    }
    states = await session.scalars(
        select(NotifyTask.state).where(NotifyTask.kind == TaskKind.DELIVER)
    )
    assert set(states) == {TaskState.CANCELLED, TaskState.DONE}


async def test_rule_based_event_reaches_the_declared_recipient(
    session: AsyncSession,
    recipient: User,
    relay: TaskRelay,
    send: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = NotifyRule(
        event_type="approval.requested",
        category=Category.TASK,
        intent=Intent.ACTIONABLE,
        template="notification.generic",
        audience=lambda payload: [UsersAudience(user_ids=[payload["owner"]])],
        channels={"*": (Channel.EMAIL,)},
    )
    monkeypatch.setitem(rules._RULES, rule.event_type, rule)
    with tenant_scope(DEFAULT_TENANT_ID):
        await emit(
            session,
            event_type=rule.event_type,
            dedupe_key="approval:1",
            produced_by="approval",
            payload={"owner": recipient.id, "title": "请审批", "summary": "审批内容"},
        )
        await session.commit()
    for _ in range(3):
        assert await relay._tick() == 1

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.kwargs["subject"] == "请审批"


async def test_periodic_tasks_remain_claimable_after_rescheduling(
    session: AsyncSession, relay: TaskRelay
) -> None:
    await ensure_periodic_tasks(session)
    for _ in range(2):
        now = datetime.now(UTC).replace(tzinfo=None)
        await session.execute(update(NotifyTask).values(fire_at=now - timedelta(seconds=1)))
        await session.commit()
        assert await relay._tick() == 2

        rows = (
            await session.execute(select(NotifyTask.kind, NotifyTask.state, NotifyTask.fire_at))
        ).all()
        assert {kind for kind, _, _ in rows} == {TaskKind.RECONCILE, TaskKind.SWEEP}
        assert all(state == TaskState.PENDING and fire_at > now for _, state, fire_at in rows)


async def test_api_restart_does_not_postpone_due_maintenance(
    session: AsyncSession, relay: TaskRelay
) -> None:
    await ensure_periodic_tasks(session)
    due = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)
    await session.execute(update(NotifyTask).values(fire_at=due))
    await session.commit()

    await ensure_periodic_tasks(session)

    assert await relay._tick() == 2

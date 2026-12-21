"""taskiq 任务：kind → 处理器。relay 只负责派发，业务逻辑在这里。

每个处理器都**自己开会话**：任务出队时那个写入它的请求早就结束了，复用请求级会话拿不到。
和 `modules/operlog/sink.py` 的理由一样。

# 后台任务必须自己进租户上下文

    msg = await load(msg_id)              # 无租户上下文 → scoping 不补条件 → 读得到
    with tenant_scope(msg.tenant_id):     # 之后所有 ORM 读写都正确归属
        await fanout(...)

不进上下文就写 sys_notify_msg 的后果：`_fill_tenant_id` 拿到 None 会"放行，落库时由列的
server_default 兜底"→ 写成 '000000'，然后按租户查的语句谁都看不见它。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.taskqueue.broker import broker
from app.core.tenant import tenant_scope
from app.infra.db import get_session_factory
from app.modules.notification.constants import TaskKind
from app.modules.notification.repository import EventRepository, TaskRepository
from app.modules.notification.wiring import (
    build_delivery_service,
    build_fanout,
    build_publish_service,
)

logger = structlog.get_logger(__name__)


async def _with_session(work: Callable[[AsyncSession], Awaitable[Any]]) -> Any:
    async with get_session_factory()() as session:
        return await work(session)


async def _finish(task_id: int) -> None:
    """把任务标成 done。

    必须做 —— 不标的话它一直是 sent，回收扫描会在超时后把它重新排队，然后重复执行一次。
    重复执行本身是安全的（任务幂等），但会白跑一遍并刷一条 warning。
    """

    async def work(session: AsyncSession) -> None:
        await TaskRepository(session).mark_done(task_id)
        await session.commit()

    await _with_session(work)


@broker.task(task_name="notify.ingest_event", retry_on_error=True, max_retries=3)
async def ingest_event(task_id: int) -> None:
    """事件 → 消息 → 触发扇出。

    没有登记规则时不是错误：事件已经幂等落库了，为一个还没配规则的事件让摄入失败会让业务方
    的写入路径挂在通知模块上。记一条 warning 结束。
    """
    from app.modules.notification.publish import MsgFactory

    async def work(session: AsyncSession) -> None:
        payload = await _payload_of(session, task_id)
        event = await EventRepository(session).find_by_id(int(payload["event_id"]))
        if event is None:
            logger.warning("事件不存在，跳过", task_id=task_id)
            return
        with tenant_scope(event.tenant_id):
            await MsgFactory(session).from_event(event)

    await _with_session(work)
    await _finish(task_id)


@broker.task(task_name="notify.fanout", retry_on_error=True, max_retries=3)
async def fanout_msg(task_id: int) -> None:
    """分块扇出。幂等、可续跑，所以重投安全。"""

    async def work(session: AsyncSession) -> None:
        payload = await _payload_of(session, task_id)
        msg_id = int(payload["msg_id"])
        service = build_publish_service(session)
        msg = await service.load_for_worker(msg_id)
        if msg is None:
            logger.warning("消息不存在，跳过扇出", msg_id=msg_id)
            return
        if msg.revoke_time is not None:
            return
        with tenant_scope(msg.tenant_id):
            specs, rule = await service.resolve_audience(msg)
            await build_fanout(session).run(msg, specs, rule=rule)

    await _with_session(work)
    await _finish(task_id)


@broker.task(task_name="notify.deliver", retry_on_error=True, max_retries=3)
async def deliver(task_id: int) -> None:
    """一条外部渠道投递。"""

    async def work(session: AsyncSession) -> None:
        payload = await _payload_of(session, task_id)
        service = build_delivery_service(session)
        await service.deliver(int(payload["delivery_id"]), attempt=int(payload["attempt"]))

    await _with_session(work)
    await _finish(task_id)


@broker.task(task_name="notify.publish", retry_on_error=True, max_retries=3)
async def publish_scheduled(task_id: int) -> None:
    """定时公告到点发布。"""

    async def work(session: AsyncSession) -> None:
        payload = await _payload_of(session, task_id)
        msg_id = int(payload["msg_id"])
        service = build_publish_service(session)
        msg = await service.load_for_worker(msg_id)
        if msg is None:
            logger.warning("消息不存在，跳过发布", msg_id=msg_id)
            return
        with tenant_scope(msg.tenant_id):
            await service.publish_now(msg)

    await _with_session(work)
    await _finish(task_id)


@broker.task(task_name="notify.propagate", retry_on_error=True, max_retries=3)
async def propagate(task_id: int) -> None:
    """修订/撤回后分块推进收件人的 change_seq，让在线客户端下次 sync 拿到变化。"""

    async def work(session: AsyncSession) -> None:
        payload = await _payload_of(session, task_id)
        service = build_publish_service(session)
        msg = await service.load_for_worker(int(payload["msg_id"]))
        if msg is None:
            return
        with tenant_scope(msg.tenant_id):
            await service.propagate(msg, retracted=bool(payload.get("retracted")))

    await _with_session(work)
    await _finish(task_id)


@broker.task(task_name="notify.reconcile", retry_on_error=True, max_retries=2)
async def reconcile(task_id: int) -> None:
    """计数器对账 + 自我重排。

    漂移不可能为零（进程被 kill、迁移脚本直接改表、代码 bug）。重要的不是修好它，是
    **知道它在漂**：drift 非零且稳定 = 正常，开始增长 = 刚上线的改动破坏了计数器维护。
    这是整个通知系统最有价值的健康信号。
    """
    from app.modules.notification.maintenance import Maintenance

    async def work(session: AsyncSession) -> None:
        await Maintenance(session).reconcile_counters()

    # 对账和清理会把同一条任务改期，不能再对这条记录做完成确认。
    await _with_session(work)


@broker.task(task_name="notify.sweep", retry_on_error=True, max_retries=2)
async def sweep(task_id: int) -> None:
    """清理已完成的任务行 + 自我重排。"""
    from app.modules.notification.maintenance import Maintenance

    async def work(session: AsyncSession) -> None:
        await Maintenance(session).sweep()

    await _with_session(work)


async def _payload_of(session: AsyncSession, task_id: int) -> dict[str, Any]:
    from app.modules.notification.models import NotifyTask

    row = await session.get(NotifyTask, task_id)
    if row is None:
        raise RuntimeError(f"任务 {task_id} 不存在")
    return dict(row.payload)


HANDLERS: dict[TaskKind, Any] = {
    TaskKind.INGEST_EVENT: ingest_event,
    TaskKind.FANOUT: fanout_msg,
    TaskKind.DELIVER: deliver,
    TaskKind.PUBLISH: publish_scheduled,
    TaskKind.PROPAGATE: propagate,
    TaskKind.RECONCILE: reconcile,
    TaskKind.SWEEP: sweep,
}

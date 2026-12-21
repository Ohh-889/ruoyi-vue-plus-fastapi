"""Relay：把任务表里到期的行搬进 taskiq。**全系统唯一从表往队列搬东西的地方。**

形状抄 `app/core/operlog/recorder.py`（asyncio.Queue + 常驻消费协程 + lifespan 启停），
但有一处关键区别：

    operlog   队列里装的是**数据** → 队列满了 = 数据丢了 → 必须告警
    这里      队列里装的是**唤醒信号** → 队列满了 = 无所谓，真相在表里

所以 `notify_pending()` 用 maxsize=1 的队列 + 静默丢弃：信号只是"别等那 1 秒了，现在就去
看表"。信号丢了、进程重启了，轮询都会兜住。

# 失败语义是至少一次

kiq 成功但标记失败会重复投递，所以**所有任务必须幂等** —— 扇出靠 PK(user_id, msg_id)，
投递靠 uq(msg_id, user_id, channel, revision)，摄入靠 uq(tenant_id, dedupe_key)。
这不是额外负担，那些唯一键本来就要有。
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from time import monotonic

import structlog
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from app.config import get_settings
from app.modules.notification.constants import TaskKind
from app.modules.notification.delivery import queue_due_deliveries
from app.modules.notification.ingest import DIRTY_FLAG
from app.modules.notification.repository import TaskRepository

logger = structlog.get_logger(__name__)


class TaskRelay:
    """领取到期任务 → kiq → 标记。它不执行业务逻辑，所以它自己重跑是安全的。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        instance_id: str,
        interval: float | None = None,
        batch: int | None = None,
        reclaim_interval: float | None = None,
    ) -> None:
        settings = get_settings()
        self._session_factory = session_factory
        self._instance_id = instance_id
        self._interval = interval if interval is not None else settings.notify_relay_interval
        self._batch = batch if batch is not None else settings.notify_relay_batch
        # 回收不跟着领取的节奏走，理由见 _reclaim_if_due。取"卡死判定时长"的一半：
        # 一行卡住之后最多再等这么久就会被捞回来。
        self._reclaim_interval = (
            reclaim_interval
            if reclaim_interval is not None
            else settings.notify_stuck_after_seconds / 2
        )
        # 下一次该回收的时刻，单调时钟。初值 0 让第一轮就回收：进程刚起来时表里很可能正
        # 躺着上一个进程崩溃留下的 sent 行，那正是回收要处理的情况。
        self._next_reclaim = 0.0
        # maxsize=1：唤醒信号不需要排队，一个就够 —— 协程醒来后会领走**所有**到期的任务
        self._wake: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
        self._task: asyncio.Task[None] | None = None

    def notify(self) -> None:
        """有活干了。同步、绝不阻塞、绝不抛异常 —— 它在 after_commit 里被调。

        队列满说明协程还没处理上一个信号，那它马上就会领到这一批，不需要再排一个。
        """
        with suppress(asyncio.QueueFull):
            self._wake.put_nowait(None)

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._task = asyncio.create_task(self._consume(), name="notify-relay")
        self._task.add_done_callback(_report_exit)
        logger.info("通知任务 relay 已启动", instance_id=self._instance_id)

    async def aclose(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        logger.info("通知任务 relay 已停止")

    async def _consume(self) -> None:
        while True:
            try:
                dispatched = await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                # 一轮失败不能带走协程 —— 那样所有后台任务都会静默停摆，而且没有任何报错。
                logger.exception("通知任务 relay 本轮失败")
                dispatched = 0

            if dispatched:
                continue  # 有活就接着领，不等信号
            # 没活了。等唤醒或超时兜底 —— 超时是必须的：别的实例写的任务行不会给本进程
            # 发内存信号，只能靠轮询发现。
            with suppress(TimeoutError):
                await asyncio.wait_for(self._wake.get(), self._interval)

    async def _tick(self) -> int:
        """领一批并派发。返回派发数量。"""
        from app.core.taskqueue.handlers import HANDLERS

        async with self._session_factory() as session:
            repo = TaskRepository(session)
            await queue_due_deliveries(session, limit=self._batch)
            await self._reclaim_if_due(repo)
            tasks = await repo.claim_due(instance_id=self._instance_id, limit=self._batch)
            # 先提交领取，再 kiq。反过来的话 worker 可能在领取提交之前就跑完并试图
            # 把这行标成 done，而那行还是 pending。
            await session.commit()

            for row in tasks:
                handler = HANDLERS.get(TaskKind(row.kind))
                if handler is None:
                    logger.error("没有对应的处理器，任务作废", kind=row.kind, task_id=row.id)
                    await repo.mark_failed(row.id, f"未注册的任务类型 {row.kind}", retry_at=None)
                    continue
                await handler.kiq(row.id)
            await session.commit()
            return len(tasks)

    async def _reclaim_if_due(self, repo: TaskRepository) -> None:
        """到点才回收，不跟着领取每秒跑一次。

        领取那条 SELECT 必须每秒跑：别的实例写的任务行不会给本进程发信号。回收找的却是卡了
        `NOTIFY_STUCK_AFTER_SECONDS`（默认 600 秒）的行，跟着一起跑等于为了找"十分钟后才可能
        出现"的行每秒写一次库 —— 空转时每个实例每天八万多次无谓的 UPDATE 事务，多实例还要乘。
        """
        now = monotonic()
        if now < self._next_reclaim:
            return
        self._next_reclaim = now + self._reclaim_interval
        await self._reclaim(repo)

    async def _reclaim(self, repo: TaskRepository) -> None:
        """回收卡死的任务。

        进程被 kill 时 state='sent' 的行会永远卡住 —— relay 已经 kiq 出去了，但执行它的
        worker 没了，或者那条 Stream 消息随 Redis 重启一起丢了。这是"表当队列"相比现成队列
        唯一多出来的手工活，换来的是卡住的任务在表里看得见（locked_by 记了实例 id），
        而队列里丢失的任务要翻 worker 日志。
        """
        threshold = datetime.now(UTC).replace(tzinfo=None) - timedelta(
            seconds=get_settings().notify_stuck_after_seconds
        )
        reclaimed = await repo.reclaim_stuck(older_than=threshold)
        if reclaimed:
            logger.warning("回收卡死的通知任务", reclaimed=reclaimed)


def _report_exit(task: asyncio.Task[None]) -> None:
    """消费协程只该被 aclose 取消。自己退出说明出了预料之外的错，必须留痕。"""
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.error("通知任务 relay 意外退出", exc_info=exc)


# --- 进程级单例 + after_commit 钩子 -----------------------------------------

_relay: TaskRelay | None = None


def get_relay() -> TaskRelay | None:
    return _relay


def set_relay(relay: TaskRelay | None) -> None:
    global _relay
    _relay = relay


def notify_pending() -> None:
    """唤醒 relay。没起 relay 时什么都不做（单进程测试、关掉通知的部署）。"""
    if _relay is not None:
        _relay.notify()


@event.listens_for(Session, "after_commit")
def _wake_after_commit(session: Session) -> None:
    """事务**真的提交之后**才唤醒。

    这就是"外发永远晚于提交"那条不变式的落点：业务代码只要 emit() 过，提交后 relay 自动
    醒过来，不用记得手工调 notify()。事务回滚的话这个钩子不触发，任务行也不存在。

    同步上下文，所以 notify() 必须同步且不阻塞（put_nowait + suppress QueueFull）。
    标记位由 ingest.emit / schedule 设置，不无条件唤醒 —— 绝大多数事务和通知无关。
    """
    if session.info.pop(DIRTY_FLAG, False):
        notify_pending()

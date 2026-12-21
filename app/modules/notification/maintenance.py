"""维护任务：计数器对账、任务表清理。都是周期任务，靠自我重排续下去。

# 为什么周期任务也走任务表

只有一种定时机制而不是两种。自我重排 + dedupe_key 保证链上永远只有一个后继 ——
即使某次执行被重试了，ON DUPLICATE KEY 也不会让它分叉成两条越跑越多的链。

启动时要兜底补排（见 runtime.py）：否则某次数据库清理把任务行删了，这条链就永久停了，
而且没有任何报错。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notification.constants import TaskKind
from app.modules.notification.ingest import schedule
from app.modules.notification.repository import CursorRepository, TaskRepository

logger = structlog.get_logger(__name__)

RECONCILE_INTERVAL = timedelta(hours=1)
SWEEP_INTERVAL = timedelta(hours=24)
# 已完成的任务行保留多久。太短会让"这条公告到底发过没有"查不到，太长会让表一直长。
TASK_RETENTION = timedelta(days=30)
_BATCH = 500

RECONCILE_KEY = f"{TaskKind.RECONCILE.value}:counters"
SWEEP_KEY = f"{TaskKind.SWEEP.value}:tasks"


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Maintenance:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._cursors = CursorRepository(session)
        self._tasks = TaskRepository(session)

    async def reconcile_counters(self) -> int:
        """重算所有用户的两个未读数，返回漂移总量。

        **漂移量本身就是这个任务最重要的产出。** 它不可能为零（进程被 kill、迁移脚本直接
        改表、代码 bug），重要的不是修好它，是知道它在漂：非零且稳定 = 正常，开始增长 =
        刚上线的改动破坏了计数器维护。这是整个通知系统最有价值的健康信号。
        """
        drift = 0
        cursor: int | None = None
        while True:
            user_ids = await self._cursors.all_user_ids(after=cursor, limit=_BATCH)
            if not user_ids:
                break
            for user_id in user_ids:
                rows, threads = await self._cursors.recount(user_id)
                current = await self._cursors.get(user_id)
                if current is None:
                    continue
                if current.unread_count != rows or current.unread_thread_count != threads:
                    drift += abs(current.unread_count - rows)
                    drift += abs(current.unread_thread_count - threads)
                    await self._cursors.set_counts(user_id, rows=rows, threads=threads)
            await self._session.commit()
            cursor = user_ids[-1]

        # 指标名固定，别改：监控告警按它配的
        logger.info("未读计数对账完成", drift=drift)
        await self._reschedule(TaskKind.RECONCILE, RECONCILE_KEY, RECONCILE_INTERVAL)
        return drift

    async def sweep(self) -> int:
        """清理已完成/已取消的任务行。"""
        purged = await self._tasks.purge_finished(
            older_than=_now() - TASK_RETENTION, limit=_BATCH * 10
        )
        await self._session.commit()
        logger.info("清理通知任务行", purged=purged)
        await self._reschedule(TaskKind.SWEEP, SWEEP_KEY, SWEEP_INTERVAL)
        return purged

    async def _reschedule(self, kind: TaskKind, key: str, interval: timedelta) -> None:
        await schedule(
            self._session,
            kind=kind,
            payload={},
            fire_at=_now() + interval,
            dedupe_key=key,
            max_attempts=3,
        )
        await self._session.commit()


async def ensure_periodic_tasks(session: AsyncSession) -> None:
    """只补缺失或已终止的任务，避免 API 频繁重启让真正的执行日期不断推迟。"""
    active = await TaskRepository(session).active_keys([RECONCILE_KEY, SWEEP_KEY])
    for kind, key, interval in (
        (TaskKind.RECONCILE, RECONCILE_KEY, RECONCILE_INTERVAL),
        (TaskKind.SWEEP, SWEEP_KEY, SWEEP_INTERVAL),
    ):
        if key not in active:
            await schedule(
                session,
                kind=kind,
                payload={},
                fire_at=_now() + interval,
                dedupe_key=key,
                max_attempts=3,
            )
    await session.commit()

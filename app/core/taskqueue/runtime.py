"""后台任务的装配：在 lifespan 里起停 relay。

排在 close_recorder 之前关：relay 要用数据库，得在引擎关掉之前排空。
"""

from __future__ import annotations

from uuid import uuid4

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.core.taskqueue.broker import broker
from app.core.taskqueue.relay import TaskRelay, set_relay

logger = structlog.get_logger(__name__)

# 进程身份。relay 领取任务时写进 locked_by —— 卡死回收和"这个任务卡在哪台机器"都靠它。
INSTANCE_ID = uuid4().hex


async def start_task_runners(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """起 broker 和 relay。关掉通知模块时直接返回。"""
    settings = get_settings()
    if not settings.notify_enabled:
        logger.info("通知模块未启用（NOTIFY_ENABLED=false），relay 不启动")
        return

    # import 一下就够：装饰器在 import 期把任务注册进 broker。不 import 的话
    # relay 派发时找不到 handler，任务会被标成"未注册的任务类型"作废。
    import app.core.taskqueue.handlers  # noqa: F401

    if not broker.is_worker_process:
        await broker.startup()

    relay = TaskRelay(session_factory, instance_id=INSTANCE_ID)
    set_relay(relay)
    await relay.start()

    from app.modules.notification.maintenance import ensure_periodic_tasks

    async with session_factory() as session:
        await ensure_periodic_tasks(session)


async def stop_task_runners() -> None:
    from app.core.taskqueue.relay import get_relay

    relay = get_relay()
    if relay is not None:
        await relay.aclose()
        set_relay(None)
    if not broker.is_worker_process:
        await broker.shutdown()

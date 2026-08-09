"""taskiq worker 进程的启动/关闭钩子。

启动命令：

    uv run taskiq worker app.core.taskqueue.worker:broker --workers 2

指向本模块而不是 `broker.py`，是因为任务定义和这几个钩子都要在 worker 进程里被 import
到 —— 指向 broker.py 的话装饰器没跑过，worker 手里是一个没有任何任务的 broker，
消息领到了也找不到处理器。

# worker 不是 API 进程的副本，四件事要自己做

`app/main.py` 的 lifespan 函数体**不会**在 worker 里跑（taskiq 只跑它自己的事件），
所以下面这些要在这里重来一遍：

    get_engine()              建引擎
    install_audit_filling()   审计列自动填充
    install_tenant_scoping()  租户条件自动补（多租户部署才装）
    start_snowflake()         雪花发号器 —— 不装的话第一条任务就抛
    start_realtime(subscribe=False)  只发布不订阅，见下

**`install_audit_filling()` 漏了不会报错**，只是后台任务写的行 create_by 全是空的。
按 `infra/db/identity.py` 的说法，定时任务本来就没有操作人、留空是对的 —— 但别是"忘了装
所以留空"，那两种在数据上分不出来。

# 为什么是 subscribe=False

worker 进程里**一条用户连接都没有**：它要往连接上推信号（发布），但自己不持有连接
（不需要订阅）。两个方向都会出问题：

- 完全不调 start_realtime → `_broker` 是 None → send_to_* 静静地只发本机，
  而本机一条连接都没有。推送不报错也不到达，是最难查的那种故障。
- 照常订阅 → 它会收下每一条跨实例投递指令，然后逐个 user 走一遍 registry.send_to_user
  全部命中 0 条。不算错，但 worker 越多这份空转越大。
"""

from __future__ import annotations

import structlog
from taskiq import TaskiqEvents, TaskiqState

from app.config import get_settings
from app.core.logger import setup_logging
from app.core.taskqueue.broker import broker

# import 一下就够：装饰器在 import 期把 7 个任务注册进 broker。
# 放在模块顶层而不是钩子里，因为 taskiq 在启动钩子之前就要知道有哪些任务。
from app.core.taskqueue.handlers import HANDLERS  # noqa: F401

# 进程身份。雪花机器号的租约挂在它上面，日志里也靠它区分是哪个 worker。
from app.core.taskqueue.runtime import INSTANCE_ID
from app.infra.db import close_engine, get_engine
from app.infra.db.scoping import install_audit_filling, install_tenant_scoping
from app.infra.realtime import close_realtime, start_realtime
from app.infra.redis import close_redis_client, get_redis_client
from app.modules.notification.snowflake import start_snowflake, stop_snowflake

logger = structlog.get_logger(__name__)

# worker 不走 app/main.py，日志得自己配一遍，否则这个进程打的日志是标准库默认格式。
setup_logging(get_settings())

__all__ = ["broker"]


@broker.on_event(TaskiqEvents.WORKER_STARTUP)
async def on_worker_startup(state: TaskiqState) -> None:
    settings = get_settings()

    redis = get_redis_client()
    get_engine()

    # 和 main.py 的 lifespan 保持一致：审计列什么部署都要填，租户条件只有多租户才补
    install_audit_filling()
    if settings.tenant_enabled:
        install_tenant_scoping()

    # 雪花要在任何任务跑起来之前 —— 扇出、建投递记录都要发号，没有它第一条任务就抛
    await start_snowflake(redis, instance_id=INSTANCE_ID)
    # 只建发布通道，不订阅。见模块文档
    await start_realtime(redis, subscribe=False)

    logger.info("通知 worker 已启动", instance_id=INSTANCE_ID, task_count=len(HANDLERS))


@broker.on_event(TaskiqEvents.WORKER_SHUTDOWN)
async def on_worker_shutdown(state: TaskiqState) -> None:
    """关闭顺序和 main.py 的 lifespan 一致：先放掉用 Redis 的东西，最后关 Redis 和引擎。"""
    await stop_snowflake()
    await close_realtime()
    await close_redis_client()
    await close_engine()
    logger.info("通知 worker 已停止", instance_id=INSTANCE_ID)

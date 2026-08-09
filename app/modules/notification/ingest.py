"""事件摄入：业务域把领域事件交给通知平台的唯一入口。

# 为什么是直接函数调用，不是 HTTP

暴露成 HTTP 接口的话，任何拿到 token 的人都能伪造任意通知 —— 包括伪造"你的密码被修改了"
这类安全告警。而任何鉴权都能被伪造成"内部调用"。所以内部调用走同进程函数调用（顺便还能
共享事务），外部系统要接入再单独开一个带签名和 event_type 白名单的口子（P1）。

# 为什么不 commit

事务边界属于调用方的用例（`app/infra/db/session.py` 的约定）。这里只 INSERT 两行然后返回：

    sys_notify_event   业务事实（幂等键唯一）
    sys_notify_task    一行 ingest_event，fire_at = now()

业务事务回滚 → 两行都没了 → 什么都不会发生。这就是**事务性发件箱**，它结构性地保证了
"外发永远晚于提交"这条不变式。靠 try/except 是保证不了的：那只能吞掉推送异常，
不能改变"推送已经发出去而事务还没提交"这个时序。

**调用方忘了 commit 的后果是通知静默不发**（session_scope 退出时回滚，不报错）。
所以业务用例的测试必须断言事件真的落库了，只断言返回值发现不了这种情况。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import require_current_tenant_id
from app.modules.notification.constants import TaskKind, TaskState
from app.modules.notification.repository import EventRepository, TaskRepository
from app.modules.notification.snowflake import next_id

logger = logging.getLogger(__name__)

# 写 outbox 行之后要唤醒 relay。用 session.info 上的标记 + after_commit 事件，
# 见 app/core/taskqueue/relay.py 里那个监听器 —— 业务代码不用记得调 notify()。
DIRTY_FLAG = "notify_outbox_dirty"


async def emit(
    session: AsyncSession,
    *,
    event_type: str,
    dedupe_key: str,
    payload: Mapping[str, Any],
    produced_by: str,
    occurred_at: datetime | None = None,
    tenant_id: str | None = None,
) -> int | None:
    """登记一条业务事件，返回 event_id；重复投递返回 None。

    `dedupe_key` 由业务方构造，形如 `flow.approved:1938`。它是**全系统唯一的幂等保证**
    （落在 uq(tenant_id, dedupe_key) 上），所以要选一个"同一业务事实必然算出同一个值"的
    表达式。用时间戳或随机数会让重复消费产生重复通知。

    `payload` 只放引用和摘要，**不放 PII 全文**：事件表是永久保留的审计源，把身份证号写进去
    意味着 GDPR 删除请求要去改历史事件。要完整内容就在渲染时回查业务库。

    不 commit。见模块文档。
    """
    resolved_tenant = tenant_id or require_current_tenant_id()
    event_id = next_id()
    now = datetime.now(UTC).replace(tzinfo=None)

    inserted = await EventRepository(session).insert_if_new(
        {
            "event_id": event_id,
            "tenant_id": resolved_tenant,
            "dedupe_key": dedupe_key,
            "event_type": event_type,
            "payload": dict(payload),
            "occurred_at": (occurred_at or datetime.now(UTC)).replace(tzinfo=None),
            "produced_by": produced_by,
            "created_at": now,
            "updated_at": now,
        }
    )
    if not inserted:
        # 同一事实被消费了两次。这是正常情况（重试、双写、消息队列的 at-least-once），
        # 不是错误 —— 记 debug 而不是 warning，否则正常运行会刷屏。
        logger.debug("事件重复，已忽略 event_type=%s dedupe_key=%s", event_type, dedupe_key)
        return None

    await TaskRepository(session).upsert(
        {
            "task_id": next_id(),
            "kind": TaskKind.INGEST_EVENT.value,
            "payload": {"event_id": event_id},
            # 立刻可领。真正的异步发生在 relay 那一侧
            "fire_at": now,
            "state": TaskState.PENDING.value,
            "dedupe_key": f"{TaskKind.INGEST_EVENT.value}:{event_id}",
            "created_at": now,
        }
    )
    session.info[DIRTY_FLAG] = True
    return event_id


async def schedule(
    session: AsyncSession,
    *,
    kind: TaskKind,
    payload: Mapping[str, Any],
    fire_at: datetime,
    dedupe_key: str,
    max_attempts: int = 8,
    open_time: datetime | None = None,
) -> None:
    """排一个到期任务。已存在同 dedupe_key 的就改期并重置为待处理。

    改期是幂等的正是靠这个 upsert：不做的话，管理员改 3 次发布时间就排出 3 个任务，
    公告发 3 次 —— 而这个 bug 只出现在"改期"这条不常测的路径上。
    """
    await TaskRepository(session).upsert(
        {
            "task_id": next_id(),
            "kind": kind.value,
            "payload": dict(payload),
            "fire_at": fire_at.replace(tzinfo=None) if fire_at.tzinfo else fire_at,
            "state": TaskState.PENDING.value,
            "max_attempts": max_attempts,
            "open_time": open_time,
            "dedupe_key": dedupe_key,
            "created_at": datetime.now(UTC).replace(tzinfo=None),
        }
    )
    session.info[DIRTY_FLAG] = True

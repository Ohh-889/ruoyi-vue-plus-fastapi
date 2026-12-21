"""处理态回写：业务对象被处理了 → 相关待办标成已处理/已取消。

调用方是**业务域**，不是用户点击。举例：

    # 审批服务批准之后
    await notify.resolve_action(session, ref_type="flow", ref_id=str(flow_id),
                                state=ActionState.DONE)
    await session.commit()

# 为什么按 (ref_type, ref_id) 而不是 msg_id

依赖方向必须单向。通知模块认识业务对象的坐标，业务域只知道自己的坐标 —— 让审批服务去记
"我当时产生了哪条通知"，等于把通知模块的主键泄漏进业务表，而且一个业务对象可能产生多条
通知（提醒、催办、超时告警），业务域没理由维护那张对照表。

# 为什么要推进 change_seq

处理态变了，用户其他设备上那条待办的按钮该消失。不推进的话，他会一直看到一个点了会报错的
"去处理"按钮。
"""

from __future__ import annotations

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import require_current_tenant_id
from app.modules.notification.constants import FANOUT_CHUNK, ActionState
from app.modules.notification.repository import (
    CursorRepository,
    InboxRepository,
    MsgRepository,
)
from app.modules.notification.sequence import advance_sequences, lock_sequences
from app.modules.notification.signal import signal_inbox_changed

logger = structlog.get_logger(__name__)


async def resolve_action(
    session: AsyncSession,
    *,
    ref_type: str,
    ref_id: str,
    state: ActionState = ActionState.DONE,
    tenant_id: str | None = None,
) -> int:
    """把指向这个业务对象的待办标成 state，返回影响的收件人数。

    只动 `action_state='pending'` 的行 —— 已经处理过的不重复计数，已读态一概不碰
    （处理态和已读态是正交的）。

    **不 commit。** 事务边界属于调用方的用例。
    """
    if state not in (ActionState.DONE, ActionState.CANCELLED):
        raise ValueError(f"处理态只能回写成 done 或 cancelled，收到 {state}")

    resolved_tenant = tenant_id or require_current_tenant_id()
    msg_ids = await MsgRepository(session).find_by_ref(resolved_tenant, ref_type, ref_id)
    if not msg_ids:
        # 业务对象没产生过通知是正常的（规则没配、受众为空、通知模块后接的）。
        # 不抛异常 —— 那会让业务方的写入路径挂在通知模块上。
        logger.debug("没有指向该引用的通知，跳过处理态回写", ref_type=ref_type, ref_id=ref_id)
        return 0

    inbox = InboxRepository(session)
    cursors = CursorRepository(session)
    total = 0
    cursor: int | None = None

    while True:
        # 一条消息可能发给几千人，分块处理。按 user_id 升序 —— 和扇出统一加锁顺序，
        # 否则和并发的"标记已读"相向而行会死锁。
        user_ids = await _recipients(inbox, msg_ids, after=cursor, limit=FANOUT_CHUNK)
        if not user_ids:
            break
        seqs = await lock_sequences(session, user_ids)
        counts = await inbox.resolve_action(msg_ids, state, seqs)
        # 同一业务对象可以多次催办，每个人实际收到的提醒数可能不同。
        by_count: dict[int, list[int]] = {}
        for uid, count in counts.items():
            by_count.setdefault(count, []).append(uid)
        for count, recipients in by_count.items():
            await advance_sequences(session, recipients, count=count)
            await cursors.add_pending(recipients, delta=-count)
        await session.flush()
        await signal_inbox_changed({uid: seqs[uid] + count - 1 for uid, count in counts.items()})
        total += len(counts)
        cursor = user_ids[-1]

    logger.info(
        "处理态已回写", ref_type=ref_type, ref_id=ref_id, state=state.value, recipients=total
    )
    return total


async def _recipients(
    inbox: InboxRepository, msg_ids: list[int], *, after: int | None, limit: int
) -> list[int]:
    """这批消息里还处于 pending 的收件人。

    只取 pending 的：已经处理过的再走一遍会把 pending_count 减成负数。
    """
    return await inbox.pending_recipients_of(msg_ids, after=after, limit=limit)

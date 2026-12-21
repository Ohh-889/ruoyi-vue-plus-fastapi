"""扇出：把一条消息写进收件人的收件箱。

四条性质必须同时成立，每条都靠一个具体机制：

    幂等         PRIMARY KEY (user_id, msg_id) + ON DUPLICATE KEY 空操作
    可续跑        msg.fanout_cursor，按 user_id 升序推进
    无死锁        块内 user_id 升序、块间独立事务
    推送晚于提交   signal_inbox_changed 在 commit() 之后

前三条合起来的效果：**一整块重跑是安全的**，所以崩溃恢复就是"从 fanout_cursor 接着来"，
不需要任何补偿逻辑。

全员受众（AllAudience）不走这里 —— 它是读扩散，只在消息上写一个 bcast_seq，
收件人查询时按自己的水位算。写扩散全员会写爆收件箱。
"""

from __future__ import annotations

from datetime import UTC, datetime

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notification.audience import AudienceResolver
from app.modules.notification.constants import (
    FANOUT_CHUNK,
    ActionState,
    Channel,
    Intent,
    PreferenceState,
    Reason,
)
from app.modules.notification.models import NotifyMsg
from app.modules.notification.repository import (
    CursorRepository,
    DeliveryRepository,
    InboxRepository,
    MsgRepository,
    PreferenceRepository,
)
from app.modules.notification.rules import (
    DEFAULT_PREFERENCES,
    LOCKED_CHANNELS,
    AudienceSpec,
    NotifyRule,
)
from app.modules.notification.sequence import advance_sequences, lock_sequences
from app.modules.notification.signal import signal_inbox_changed
from app.modules.notification.snowflake import next_id

logger = structlog.get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Fanout:
    """一条消息的扇出。

    自己管事务：每块一个事务，提交之后才推信号。所以它**不能**被包在别人的事务里 ——
    调用方（taskiq 任务）拿到的是一个专用会话。
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        audience: AudienceResolver,
        preferences: PreferenceRepository,
    ) -> None:
        self._session = session
        self._audience = audience
        self._preferences = preferences
        self._inbox = InboxRepository(session)
        self._cursors = CursorRepository(session)
        self._msgs = MsgRepository(session)
        self._deliveries = DeliveryRepository(session)

    async def run(
        self, msg: NotifyMsg, specs: list[AudienceSpec], *, rule: NotifyRule | None = None
    ) -> int:
        """扇出，返回实际新增的收件箱行数。

        rule 为 None 时（人工发布的公告）用 intent 对应的默认渠道 —— 公告没有规则，
        它的渠道由发布者在界面上选，已经写进 msg 上了。
        """
        total = 0
        cursor = msg.fanout_cursor
        while True:
            chunk = await self._next_chunk(msg, specs, after=cursor)
            if not chunk:
                break
            total += await self._write_chunk(msg, chunk, rule=rule)
            cursor = chunk[-1][0]

        await self._msgs.finish_fanout(msg.id)
        await self._session.commit()
        logger.info("扇出完成", msg_id=msg.id, inbox_rows=total)
        return total

    async def _next_chunk(
        self, msg: NotifyMsg, specs: list[AudienceSpec], *, after: int | None
    ) -> list[tuple[int, Reason]]:
        async for chunk in self._audience.iterate(
            specs, tenant_id=msg.tenant_id, after=after, chunk_size=FANOUT_CHUNK
        ):
            return chunk
        return []

    async def _write_chunk(
        self, msg: NotifyMsg, chunk: list[tuple[int, Reason]], *, rule: NotifyRule | None
    ) -> int:
        """一块的写入。一个事务，提交后推信号。"""
        # 升序：所有加锁路径统一，否则和单用户"标记已读"相向而行会死锁
        chunk = sorted(chunk)
        user_ids = [user_id for user_id, _ in chunk]

        seqs = await lock_sequences(self._session, user_ids)
        inserted = await self._inbox.insert_entries(
            msg.id,
            [
                {
                    "user_id": user_id,
                    "msg_id": msg.id,
                    # 插入时两个序号相同。之后 change_seq 会被各种变更推进，entry_seq 永不变
                    "entry_seq": seqs[user_id],
                    "change_seq": seqs[user_id],
                    "action_state": (
                        ActionState.PENDING.value if msg.action else ActionState.NONE.value
                    ),
                    # 从消息冗余过来的不可变字段，让列表查询不用 join
                    "category": msg.category,
                    "intent": msg.intent,
                    "priority": msg.priority,
                    "publish_time": msg.publish_time or _now(),
                    "expire_time": msg.expire_time,
                    "collapse_key": msg.collapse_key,
                }
                for user_id in user_ids
            ],
            seqs,
        )

        await advance_sequences(self._session, inserted.keys())
        await self._bump_counters(msg, list(inserted))
        await self._queue_external(msg, chunk, rule=rule)
        await self._msgs.set_fanout_cursor(msg.id, user_ids[-1])
        await self._session.commit()

        # ★ 提交之后才推。提交前推的话，事务回滚后客户端会把游标推进到一个不存在的值，
        #   然后永久跳过那条消息。
        if inserted:
            await signal_inbox_changed(inserted)
        return len(inserted)

    async def _bump_counters(self, msg: NotifyMsg, user_ids: list[int]) -> None:
        """维护两个未读数。

        collapse_key 为空时（待办、导入完成、安全告警 —— 绝大多数通知）行数和会话数一起加，
        不付额外查询的成本。只有协作类通知才需要判断"这是不是一个新会话"。
        """
        pending = 1 if msg.action else 0
        if msg.collapse_key is None:
            await self._cursors.add_unread(user_ids, rows=1, threads=1, pending=pending)
            return

        already = await self._cursors.threads_already_unread(
            user_ids, msg.collapse_key, exclude_msg_id=msg.id
        )
        fresh = [uid for uid in user_ids if uid not in already]
        await self._cursors.add_unread(user_ids, rows=1, threads=0, pending=pending)
        if fresh:
            await self._cursors.add_unread(fresh, rows=0, threads=1)

    async def _queue_external(
        self, msg: NotifyMsg, chunk: list[tuple[int, Reason]], *, rule: NotifyRule | None
    ) -> None:
        """给这一块的人排外部渠道投递。

        站内不在这里 —— 它的"投递"就是刚写的那行收件箱。实时推送也不在，它是易失提示。
        给这两个建投递记录是纯写放大。
        """
        prefs = await self._preferences.of_users([uid for uid, _ in chunk])
        rows: list[dict] = []
        for user_id, reason in chunk:
            for channel in self._channels_for(msg, reason, prefs.get(user_id, {}), rule=rule):
                rows.append(
                    {
                        "delivery_id": next_id(),
                        "msg_id": msg.id,
                        "user_id": user_id,
                        "channel": channel.value,
                        # revision 进唯一键：修订后"重新提醒"要能重发
                        "revision": msg.revision,
                        "created_at": _now(),
                        "next_retry_at": _now(),
                    }
                )
        await self._deliveries.insert_batch(rows)

    @staticmethod
    def _channels_for(
        msg: NotifyMsg,
        reason: Reason,
        user_prefs: dict[tuple[str, str], str],
        *,
        rule: NotifyRule | None,
    ) -> list[Channel]:
        """策略栈求交，返回**外部**渠道（不含 inapp）。

        顺序是从上往下收窄，每一层只能减不能加：

            系统策略（locked）  → 不可关的组合，用户偏好动不了
            规则建议（rule）    → 这类事件该走哪些渠道
            用户偏好           → 用户自己关掉的

        站内永远不参与：它是唯一真相，已读态得有地方存。策略层只决定外发。
        """
        intent = Intent(msg.intent)
        suggested = rule.channels_for(reason) if rule else _default_channels(intent)
        locked = rule.locked_for(reason) if rule else LOCKED_CHANNELS.get(intent, frozenset())

        out: list[Channel] = []
        for channel in suggested:
            if channel is Channel.INAPP:
                continue
            if channel in locked:
                out.append(channel)
                continue
            state = user_prefs.get((intent.value, channel.value))
            if state is None:
                state = DEFAULT_PREFERENCES.get(intent, {}).get(channel, PreferenceState.OFF.value)
            if state == PreferenceState.ON.value:
                out.append(channel)
            # DIGEST 档 P0 不投递（摘要投递是 P1），但偏好里的档位先存在 —— 只给开/关两档
            # 的话用户只能在"太吵"和"啥都收不到"之间选，然后他会选关掉。
        return out


def _default_channels(intent: Intent) -> tuple[Channel, ...]:
    """人工发布的公告没有规则，按 intent 的默认矩阵里开着的那些算。"""
    defaults = DEFAULT_PREFERENCES.get(intent, {})
    return tuple(
        channel
        for channel, state in defaults.items()
        if state == PreferenceState.ON.value and channel is not Channel.INAPP
    )

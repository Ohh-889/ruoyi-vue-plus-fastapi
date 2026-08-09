"""收件箱读侧：list / sync / counts / read / dismiss。

这一层的方法**全部**以当前登录用户为主体。`user_id` 由调用方（路由）从 CurrentUserDep 取，
不从请求参数来 —— 收件箱四张表不带 tenant_id（见 models.py），user_id 这道闸是唯一的越权
防线，所以它不能是"调用方可以传的一个值"。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow
from app.modules.notification.constants import (
    SYNC_PAGE_SIZE,
    SYNC_TRUNCATE_THRESHOLD,
    ActionState,
)
from app.modules.notification.exceptions import MsgNotFound
from app.modules.notification.listing import InboxCriteria
from app.modules.notification.models import NotifyInbox, NotifyMsg
from app.modules.notification.repository import (
    CursorRepository,
    InboxRepository,
    MsgRepository,
)
from app.modules.notification.sequence import allocate_seq
from app.modules.notification.signal import signal_inbox_changed

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class InboxItemView:
    """一条收件箱条目的对外视图。内容来自 msg，状态来自 inbox 行。"""

    msg_id: int
    entry_seq: int
    change_seq: int
    category: str
    intent: str
    priority: str
    title: str
    summary: str
    ref_type: str | None
    ref_id: str | None
    action: dict | None
    collapse_key: str | None
    publish_time: datetime
    expire_time: datetime | None
    read_time: datetime | None
    action_state: str
    retracted: bool
    revision: int


@dataclass(frozen=True, slots=True)
class CountsView:
    """徽标和 Tab 上的数字。

    unread 是**行数**，unread_threads 是**会话数**，徽标显示后者：一篇被评论 12 次的文档
    + 2 条独立通知 = 14 行 / 3 个会话，而面板里按 collapse_key 分组只有 3 组。徽标显示 14
    的话用户会找那 11 条去哪了。
    """

    unread: int
    unread_threads: int
    pending: int
    by_category: dict[str, int]


@dataclass(frozen=True, slots=True)
class SyncChange:
    """一条增量。op 决定客户端怎么处理。"""

    change_seq: int
    op: str  # upsert | patch | retract
    item: InboxItemView


@dataclass(frozen=True, slots=True)
class SyncView:
    changes: list[SyncChange]
    broadcasts: list[InboxItemView]
    inbox_cursor: int
    bcast_cursor: int
    counts: CountsView
    truncated: bool


@dataclass(frozen=True, slots=True)
class WriteResult:
    """写操作的回执：新游标 + 权威计数。

    客户端**不自己加减未读数**，直接采用这里的值。自己算的话，两个标签页同时点已读就会
    各减一次，而实际只改了一行。
    """

    affected: int
    change_seq: int
    counts: CountsView


class InboxService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._inbox = InboxRepository(session)
        self._cursors = CursorRepository(session)
        self._msgs = MsgRepository(session)

    # -- 读 --

    async def page(
        self, user_id: int, criteria: InboxCriteria, window: PageWindow
    ) -> PageResult[InboxItemView]:
        """分页列表。内容要 join msg 取，状态在 inbox 行上。"""
        result = await self._inbox.page(user_id, criteria, window)
        if not result.records:
            return PageResult(records=[], total=result.total)
        stmt = select(NotifyMsg).where(NotifyMsg.id.in_([e.msg_id for e in result.records]))
        msgs = {msg.id: msg for msg in (await self._session.scalars(stmt)).all()}
        return PageResult(
            records=[
                _view(entry, msgs[entry.msg_id]) for entry in result.records if entry.msg_id in msgs
            ],
            total=result.total,
        )

    async def counts(self, user_id: int) -> CountsView:
        """O(1) 取计数器 + 一条分组查询。

        计数器和变更在同一个事务里维护，所以这里不用 COUNT(*) 全表 —— 未读数是最高频的读
        （每个页面的铃铛都要），走计数器是必须的。
        """
        cursor = await self._cursors.get(user_id)
        by_category = await self._inbox.counts_by_category(user_id)
        if cursor is None:
            return CountsView(unread=0, unread_threads=0, pending=0, by_category=by_category)
        return CountsView(
            unread=cursor.unread_count,
            unread_threads=cursor.unread_thread_count,
            pending=cursor.pending_count,
            by_category=by_category,
        )

    async def sync(self, user_id: int, tenant_id: str, *, inbox: int, bcast: int) -> SyncView:
        """增量对账。

        一个接口同时解决五件事：重复推送（change_seq <= 游标直接丢）、断线补齐、多设备已读
        同步、未读数漂移（每次返回权威值）、落后太多（truncated 全量重载）。
        """
        counts = await self.counts(user_id)
        cursor = await self._cursors.get(user_id)
        latest = cursor.next_seq - 1 if cursor else 0

        if inbox > 0 and latest - inbox > SYNC_TRUNCATE_THRESHOLD:
            # 落后太多。不返回增量，让客户端丢掉本地缓存全量重拉 —— 否则一个离线两个月的
            # 客户端会拉爆接口。
            return SyncView([], [], inbox, bcast, counts, truncated=True)

        rows = await self._inbox.changes_since(user_id, inbox, SYNC_PAGE_SIZE)
        changes = [
            SyncChange(
                change_seq=entry.change_seq,
                # entry_seq != change_seq 说明这行被改过（已读、处理态、修订），
                # 客户端只更新状态、不改列表位置；相等说明是新插入的
                op=_op_of(entry),
                item=_view(entry, msg),
            )
            for entry, msg in rows
        ]

        # ★ 游标只能来自本次返回行的最大 change_seq，绝不单独 SELECT MAX()。
        #   读接口走只读副本时，副本可能已推进到 1045 但只返回到 1040 的行 —— 把游标设成
        #   1045 就永久跳过了 1041~1045。空结果时游标原地不动，下次再来。
        next_inbox = max((c.change_seq for c in changes), default=inbox)

        broadcasts = await self._msgs.bcast_feed(tenant_id, user_id, bcast, SYNC_PAGE_SIZE)
        next_bcast = max((m.bcast_seq or 0 for m in broadcasts), default=bcast)

        return SyncView(
            changes=changes,
            broadcasts=[_bcast_view(msg) for msg in broadcasts],
            inbox_cursor=next_inbox,
            bcast_cursor=next_bcast,
            counts=counts,
            truncated=False,
        )

    async def detail(self, user_id: int, msg_id: int) -> tuple[InboxItemView, str | None]:
        """详情，含正文。

        **不自动标已读。** GET 有副作用等于不可缓存、不可重试，而且"预览"和"已读"无法区分。
        已读是显式的 POST /read。
        """
        entry = await self._inbox.find(user_id, msg_id)
        msg = await self._msgs.find_by_id(msg_id) if entry is not None else None
        if entry is None or msg is None:
            raise MsgNotFound(msg_id)
        return _view(entry, msg), msg.body

    # -- 写 --

    async def mark_read(self, user_id: int, msg_ids: list[int]) -> WriteResult:
        """批量标记已读。一次往返，不是 for 循环里查一条改一条。"""
        seq = await allocate_seq(self._session, user_id)
        affected = await self._inbox.mark_read(user_id, msg_ids, seq)
        await self._adjust_counters(user_id, delta=-affected)
        await self._session.commit()
        if affected:
            await signal_inbox_changed({user_id: seq})
        return WriteResult(affected, seq, await self.counts(user_id))

    async def mark_unread(self, user_id: int, msg_ids: list[int]) -> WriteResult:
        """取消已读。用户拿它当"稍后处理"，所以已读是可逆的。"""
        seq = await allocate_seq(self._session, user_id)
        affected = await self._inbox.mark_unread(user_id, msg_ids, seq)
        await self._adjust_counters(user_id, delta=affected)
        await self._session.commit()
        if affected:
            await signal_inbox_changed({user_id: seq})
        return WriteResult(affected, seq, await self.counts(user_id))

    async def mark_all_read(self, user_id: int) -> WriteResult:
        """全部已读。计数器直接归零，不逐条减 —— 这是唯一能安全归零的场景。"""
        seq = await allocate_seq(self._session, user_id)
        unread = await self._unread_msg_ids(user_id)
        affected = await self._inbox.mark_read(user_id, unread, seq)
        await self._cursors.set_counts(user_id, rows=0, threads=0)
        await self._session.commit()
        if affected:
            await signal_inbox_changed({user_id: seq})
        return WriteResult(affected, seq, await self.counts(user_id))

    async def dismiss(self, user_id: int, msg_ids: list[int]) -> WriteResult:
        """从视图移除。不删数据 —— 审计和统计还要用。

        未读的被移除时也要减未读数，否则徽标显示的数字对应不上任何看得见的东西。
        """
        unread_before = set(await self._unread_msg_ids(user_id)) & set(msg_ids)
        seq = await allocate_seq(self._session, user_id)
        affected = await self._inbox.dismiss(user_id, msg_ids, seq)
        if unread_before:
            await self._adjust_counters(user_id, delta=-len(unread_before))
        await self._session.commit()
        if affected:
            await signal_inbox_changed({user_id: seq})
        return WriteResult(affected, seq, await self.counts(user_id))

    async def read_broadcast(self, user_id: int, msg_id: int) -> None:
        """标记一条全员公告已读。惰性插入 —— 只有真的操作过才有行。"""
        await self._msgs.mark_bcast_state(user_id, msg_id, read=True)
        msg = await self._msgs.find_by_id(msg_id)
        if msg is not None and msg.bcast_seq is not None:
            await self._cursors.advance_bcast(user_id, msg.bcast_seq)
        await self._session.commit()

    async def _adjust_counters(self, user_id: int, *, delta: int) -> None:
        """按行数增减两个计数器。

        会话数这里按行数同步加减，是个**已知的近似**：一篇文档的 3 条评论全标已读时，
        会话数会减 3 而实际只该减 1。对账任务（reconcile）会把它纠回来，而 unread_drift
        指标会显示这个漂移量。精确维护要在每次标已读时查"这个 collapse_key 下还有没有未读"，
        那是给最高频的写路径加一次查询，不划算。
        """
        if delta == 0:
            return
        await self._cursors.add_unread_for(user_id, rows=delta, threads=delta)

    async def _unread_msg_ids(self, user_id: int) -> list[int]:
        stmt = select(NotifyInbox.msg_id).where(
            NotifyInbox.user_id == user_id,
            NotifyInbox.read_time.is_(None),
            NotifyInbox.dismiss_time.is_(None),
        )
        return list((await self._session.scalars(stmt)).all())


def _op_of(entry: NotifyInbox) -> str:
    if entry.retracted:
        return "retract"
    return "patch" if entry.entry_seq != entry.change_seq else "upsert"


def _view(entry: NotifyInbox, msg: NotifyMsg) -> InboxItemView:
    return InboxItemView(
        msg_id=entry.msg_id,
        entry_seq=entry.entry_seq,
        change_seq=entry.change_seq,
        category=entry.category,
        intent=entry.intent,
        priority=entry.priority,
        title=msg.title,
        summary=msg.summary,
        ref_type=msg.ref_type,
        ref_id=msg.ref_id,
        action=msg.action,
        collapse_key=entry.collapse_key,
        publish_time=entry.publish_time,
        expire_time=entry.expire_time,
        read_time=entry.read_time,
        action_state=entry.action_state,
        retracted=entry.retracted,
        revision=msg.revision,
    )


def _bcast_view(msg: NotifyMsg) -> InboxItemView:
    """全员公告没有收件箱行，状态字段用默认值填。

    客户端把它和普通条目一样渲染，区别只在已读要调 /broadcast/{id}/read 而不是 /read。
    """
    return InboxItemView(
        msg_id=msg.id,
        entry_seq=msg.bcast_seq or 0,
        change_seq=msg.bcast_seq or 0,
        category=msg.category,
        intent=msg.intent,
        priority=msg.priority,
        title=msg.title,
        summary=msg.summary,
        ref_type=msg.ref_type,
        ref_id=msg.ref_id,
        action=msg.action,
        collapse_key=msg.collapse_key,
        publish_time=msg.publish_time or msg.created_at,
        expire_time=msg.expire_time,
        read_time=None,
        action_state=ActionState.NONE.value,
        retracted=False,
        revision=msg.revision,
    )

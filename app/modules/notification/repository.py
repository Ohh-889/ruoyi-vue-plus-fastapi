"""通知模块的持久化。按聚合分成四个仓储，都不提交 —— 事务边界在用例上。

**批量写入用 Core insert()，那绕过 ORM 的 before_flush**，所以 scoping.py 的租户填充和审计
填充都不会发生。这里唯一带 tenant_id 又批量写的表是 sys_notify_delivery，而它按 models.py
的决定不带那一列，所以这一枪躲过了。加新表时要记得这一点：Core insert 到 TenantScoped 的表
上，tenant_id 会静默落成 server_default（'000000'），然后查询时被租户条件过滤掉 ——
用户一条通知都看不到，全链路零报错。
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Insert, Select, case, func, or_, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortDirection
from app.infra.db.dml import affected_rows
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.notification.constants import (
    ActionState,
    DeliveryState,
    FanoutState,
    MsgStatus,
    TaskState,
)
from app.modules.notification.listing import InboxCriteria, MsgCriteria
from app.modules.notification.models import (
    NotifyBcastState,
    NotifyCursor,
    NotifyDelivery,
    NotifyEvent,
    NotifyInbox,
    NotifyMsg,
    NotifyMsgRevision,
    NotifyPreference,
    NotifyTask,
)


def _now() -> datetime:
    """统一用 naive UTC。

    列是 DATETIME（不带时区），存 aware 值时 asyncmy 会按本地时区转换一次，
    而读回来是 naive —— 写进去和读出来对不上，且不报错。
    """
    return datetime.now(UTC).replace(tzinfo=None)


def _clamped(column, delta: int):
    """column + delta，但不小于 0。方言无关。"""
    total = column + delta
    return case((total < 0, 0), else_=total)


def _on_conflict_nothing(
    session: AsyncSession,
    table: type[Any],
    values: list[dict[str, Any]],
    index_elements: list[str],
) -> Insert:
    """批量插入，主键/唯一键冲突就跳过。

    MySQL 用 ON DUPLICATE KEY UPDATE 写一个空操作，**不用 INSERT IGNORE**：后者会把字段
    截断、类型错误一起吞掉，只留下"没插进去"这个结果，而那两种是真 bug。
    """
    if session.bind is not None and session.bind.dialect.name == "sqlite":
        sqlite_stmt = sqlite_insert(table).values(values)
        return sqlite_stmt.on_conflict_do_nothing(index_elements=index_elements)
    mysql_stmt = mysql_insert(table).values(values)
    first = index_elements[0]
    return mysql_stmt.on_duplicate_key_update({first: getattr(mysql_stmt.inserted, first)})


# --- 收件箱 -----------------------------------------------------------------

# 收件人可对自己的收件箱条目执行的状态变更。
type InboxChange = Literal["read", "unread", "dismiss"]

_INBOX_SORT_COLUMNS = {
    "publishTime": NotifyInbox.publish_time,
    "priority": NotifyInbox.priority,
    "entrySeq": NotifyInbox.entry_seq,
}


class InboxRepository:
    """收件箱的读写。所有方法都以 user_id 为第一参数，且调用方必须传当前登录用户的 id。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # -- 读 --

    async def page(
        self, user_id: int, criteria: InboxCriteria, window: PageWindow
    ) -> PageResult[NotifyInbox]:
        """分页查收件箱。

        用项目现成的 offset 分页（PageWindow → paginate_scalars → PageResult），不自己发明
        游标分页：通知中心是个带页码的表格页，前端所有表格组件都按 records/total/current/size
        取数，换一套形状等于全站表格组件要为它开特例。

        排序默认 entry_seq 倒序，**优先级不参与**。按优先级排会让"加载更多"错位 ——
        两条消息的相对位置取决于 priority，而服务端没法从"上一页最后一条"推出下一页从哪开始。
        紧急消息要突出就在面板里单开一个区块（独立查询），不插队到主列表。
        """
        stmt = self._filtered(user_id, criteria)
        stmt = apply_sort(
            stmt,
            criteria.sort,
            columns=_INBOX_SORT_COLUMNS,
            tiebreak_field="entrySeq",
            tiebreak_direction=SortDirection.DESC,
            default=(NotifyInbox.entry_seq.desc(),),
        )
        return await paginate_scalars(self._session, stmt, window)

    async def changes_since(
        self, user_id: int, since: int, limit: int
    ) -> list[tuple[NotifyInbox, NotifyMsg]]:
        """增量同步：change_seq 大于 since 的条目，连同消息内容。

        按 change_seq 升序 —— 调用方要拿"本次返回的最大 change_seq"当新游标，
        乱序的话那个最大值可能跳过中间的行。
        """
        stmt = (
            select(NotifyInbox, NotifyMsg)
            .join(NotifyMsg, NotifyMsg.id == NotifyInbox.msg_id)
            .where(NotifyInbox.user_id == user_id, NotifyInbox.change_seq > since)
            .order_by(NotifyInbox.change_seq)
            .limit(limit)
        )
        return [(row[0], row[1]) for row in (await self._session.execute(stmt)).all()]

    async def find(self, user_id: int, msg_id: int) -> NotifyInbox | None:
        stmt = select(NotifyInbox).where(
            NotifyInbox.user_id == user_id, NotifyInbox.msg_id == msg_id
        )
        return await self._session.scalar(stmt)

    async def counts_by_category(self, user_id: int) -> dict[str, int]:
        """未读数按分类分组，给 Tab 上的小数字用。"""
        stmt = (
            select(NotifyInbox.category, func.count())
            .where(
                NotifyInbox.user_id == user_id,
                NotifyInbox.read_time.is_(None),
                NotifyInbox.dismiss_time.is_(None),
            )
            .group_by(NotifyInbox.category)
        )
        return {row[0]: int(row[1]) for row in (await self._session.execute(stmt)).all()}

    async def recipients_of(self, msg_id: int, *, after: int | None, limit: int) -> list[int]:
        """这条消息发给了谁。修订/撤回传播和送达统计都要它。

        走 ix_sys_notify_inbox_msg —— 主键最左是 user_id，按 msg_id 查用不上它，
        没有那条索引这里就是全表扫，而每次撤回都会走到。

        按 user_id 升序：传播时要按这个顺序取号加锁，和扇出统一。
        """
        stmt = select(NotifyInbox.user_id).where(NotifyInbox.msg_id == msg_id)
        if after is not None:
            stmt = stmt.where(NotifyInbox.user_id > after)
        stmt = stmt.order_by(NotifyInbox.user_id).limit(limit)
        return list((await self._session.scalars(stmt)).all())

    async def pending_recipients_of(
        self, msg_ids: Collection[int], *, after: int | None, limit: int
    ) -> list[int]:
        """这批消息里还处于待处理的收件人，按 user_id 升序。

        只取 pending：已经处理过的再走一遍会把 pending_count 减成负数，而那个数字会一直
        显示在面板上。
        """
        if not msg_ids:
            return []
        stmt = select(NotifyInbox.user_id).where(
            NotifyInbox.msg_id.in_(set(msg_ids)),
            NotifyInbox.action_state == ActionState.PENDING.value,
        )
        if after is not None:
            stmt = stmt.where(NotifyInbox.user_id > after)
        stmt = stmt.order_by(NotifyInbox.user_id).distinct().limit(limit)
        return list((await self._session.scalars(stmt)).all())

    async def delivery_stats(self, msg_id: int) -> tuple[int, int, int]:
        """(送达, 已读, 已处理)。送达就是收件箱行数 —— 站内的"投递"就是那一行本身。"""
        stmt = select(
            func.count(),
            # 不用 func.iif：那是 sqlite 方言，MySQL 8 没有这个函数。case() 两边都认。
            func.sum(case((NotifyInbox.read_time.is_not(None), 1), else_=0)),
            func.sum(case((NotifyInbox.action_state == ActionState.DONE.value, 1), else_=0)),
        ).where(NotifyInbox.msg_id == msg_id)
        row = (await self._session.execute(stmt)).one()
        return int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)

    def _filtered(self, user_id: int, criteria: InboxCriteria) -> Select[tuple[NotifyInbox]]:
        stmt = select(NotifyInbox).where(NotifyInbox.user_id == user_id)
        if not criteria.include_dismissed:
            stmt = stmt.where(NotifyInbox.dismiss_time.is_(None))
        if criteria.category is not None:
            stmt = stmt.where(NotifyInbox.category == criteria.category.value)
        if criteria.priority is not None:
            stmt = stmt.where(NotifyInbox.priority == criteria.priority)
        if criteria.unread is True:
            stmt = stmt.where(NotifyInbox.read_time.is_(None))
        elif criteria.unread is False:
            stmt = stmt.where(NotifyInbox.read_time.is_not(None))
        if criteria.action_state is not None:
            stmt = stmt.where(NotifyInbox.action_state == criteria.action_state.value)
        return stmt

    # -- 写 --

    async def insert_entries(
        self, msg_id: int, rows: list[dict], seqs: dict[int, int]
    ) -> dict[int, int]:
        """返回本次实际插入的收件人及其序号。调用前必须已锁住这批人的游标。"""
        if not rows:
            return {}
        await self._session.execute(
            _on_conflict_nothing(self._session, NotifyInbox, rows, ["user_id", "msg_id"])
        )
        # MySQL 的空更新也可能算进 rowcount，且总行数无法区分同一块里的新旧收件人。
        # entry_seq 永不变，只有新行会带本次分配的号。锁定读能看到并发重跑刚提交的行。
        stmt = (
            select(NotifyInbox.user_id, NotifyInbox.entry_seq)
            .where(NotifyInbox.msg_id == msg_id, NotifyInbox.user_id.in_(seqs.keys()))
            .with_for_update()
        )
        return {uid: seq for uid, seq in await self._session.execute(stmt) if seqs[uid] == seq}

    async def change_entries(
        self, user_id: int, msg_ids: Collection[int] | None, change: InboxChange, first_seq: int
    ) -> tuple[int, int | None]:
        """在游标锁下更新可见条目，返回变更行数和未读增量。涉及折叠会话时用 None 提示重算。"""
        stmt = select(NotifyInbox.msg_id, NotifyInbox.read_time, NotifyInbox.collapse_key).where(
            NotifyInbox.user_id == user_id, NotifyInbox.dismiss_time.is_(None)
        )
        if msg_ids is not None:
            stmt = stmt.where(NotifyInbox.msg_id.in_(set(msg_ids)))
        if change == "read":
            stmt = stmt.where(NotifyInbox.read_time.is_(None))
        elif change == "unread":
            stmt = stmt.where(NotifyInbox.read_time.is_not(None))

        # MySQL 可重复读下，普通查询可能来自等待游标锁之前的快照。
        rows = (
            await self._session.execute(stmt.order_by(NotifyInbox.msg_id).with_for_update())
        ).all()
        ids = [row.msg_id for row in rows]
        if change == "dismiss":
            await self._update_with_seqs(user_id, ids, first_seq, dismiss_time=_now())
        else:
            read_time = _now() if change == "read" else None
            await self._update_with_seqs(user_id, ids, first_seq, read_time=read_time)

        if any(row.collapse_key is not None for row in rows):
            return len(ids), None
        delta = len(ids) if change == "unread" else -sum(row.read_time is None for row in rows)
        return len(ids), delta

    async def _update_with_seqs(
        self, user_id: int, msg_ids: list[int], first_seq: int, **values: str | datetime | None
    ) -> None:
        """给每条变更独立的序号，保证同步分页恰好落在一批变更中间时仍能读到后半批。"""
        # 全部已读没有请求条数上限。控制每条 CASE 的占位符数量，仍在同一事务内提交。
        batch_size = 200
        for start in range(0, len(msg_ids), batch_size):
            batch = msg_ids[start : start + batch_size]
            seqs = {mid: first_seq + i for i, mid in enumerate(batch, start)}
            await self._session.execute(
                update(NotifyInbox)
                .where(NotifyInbox.user_id == user_id, NotifyInbox.msg_id.in_(batch))
                .values(change_seq=case(seqs, value=NotifyInbox.msg_id), **values)
            )

    async def bump_change_seq(self, msg_id: int, seqs: dict[int, int], *, retracted: bool) -> None:
        """修订/撤回传播：给这批收件人推进 change_seq，让在线客户端下次 sync 拿到变化。

        逐条 UPDATE 而不是一条 CASE WHEN：每人的新 seq 不同，CASE WHEN 拼几百个分支的
        SQL 文本比几百次小 UPDATE 更难调优也更容易撞上语句长度上限。这段跑在后台任务里，
        不在请求路径上。
        """
        for user_id, seq in sorted(seqs.items()):
            values: dict = {"change_seq": seq}
            if retracted:
                values["retracted"] = True
            await self._session.execute(
                update(NotifyInbox)
                .where(NotifyInbox.user_id == user_id, NotifyInbox.msg_id == msg_id)
                .values(**values)
            )

    async def resolve_action(
        self, msg_ids: Collection[int], state: ActionState, seqs: dict[int, int]
    ) -> dict[int, int]:
        """游标锁下重新确认仍待处理的条目，返回每个用户实际处理的行数。"""
        stmt = (
            select(NotifyInbox.user_id, NotifyInbox.msg_id)
            .where(
                NotifyInbox.user_id.in_(seqs.keys()),
                NotifyInbox.msg_id.in_(msg_ids),
                NotifyInbox.action_state == ActionState.PENDING.value,
            )
            .order_by(NotifyInbox.user_id, NotifyInbox.msg_id)
            .with_for_update()
        )
        pending: dict[int, list[int]] = {}
        for uid, mid in await self._session.execute(stmt):
            pending.setdefault(uid, []).append(mid)
        now = _now()
        for uid, ids in pending.items():
            await self._update_with_seqs(
                uid, ids, seqs[uid], action_state=state.value, action_time=now
            )
        return {uid: len(ids) for uid, ids in pending.items()}


# --- 游标与计数器 -------------------------------------------------------------


class CursorRepository:
    """计数器的维护。next_seq 不在这里写 —— 那是 sequence.py 的专属。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: int) -> NotifyCursor | None:
        return await self._session.get(NotifyCursor, user_id)

    async def add_unread(
        self, user_ids: Collection[int], *, rows: int, threads: int, pending: int = 0
    ) -> None:
        """给这批用户的计数器加数。rows / threads 分开传，见 models.py 里两个未读数的说明。"""
        if not user_ids or (rows == 0 and threads == 0 and pending == 0):
            return
        await self._session.execute(
            update(NotifyCursor)
            .where(NotifyCursor.user_id.in_(set(user_ids)))
            .values(
                unread_count=NotifyCursor.unread_count + rows,
                unread_thread_count=NotifyCursor.unread_thread_count + threads,
                pending_count=NotifyCursor.pending_count + pending,
            )
        )

    async def add_pending(self, user_ids: Collection[int], *, delta: int) -> None:
        """只动待办数。处理态和已读态正交，所以它不跟着未读数走。"""
        if not user_ids or delta == 0:
            return
        await self._session.execute(
            update(NotifyCursor)
            .where(NotifyCursor.user_id.in_(set(user_ids)))
            .values(pending_count=_clamped(NotifyCursor.pending_count, delta))
        )

    async def add_unread_for(self, user_id: int, *, rows: int, threads: int) -> None:
        """单用户版。rows/threads 可以为负（标记已读时）。

        夹到 0 以下不允许：计数器一定会在某些边界漂移（进程被 kill、迁移脚本直接改表），
        漂到负数比漂到 3 更难看，而且负数会让前端的徽标显示 "-1"。

        用 case() 而不是 greatest()/max()：MySQL 的标量版叫 GREATEST，sqlite 叫 max，
        而 SQLAlchemy 的 func.max 在 MySQL 上会渲染成聚合 MAX() —— 那在 UPDATE 里直接报错。
        """
        await self._session.execute(
            update(NotifyCursor)
            .where(NotifyCursor.user_id == user_id)
            .values(
                unread_count=_clamped(NotifyCursor.unread_count, rows),
                unread_thread_count=_clamped(NotifyCursor.unread_thread_count, threads),
            )
        )

    async def threads_already_unread(
        self, user_ids: Collection[int], collapse_key: str, exclude_msg_id: int
    ) -> set[int]:
        """这批人里，谁在这个 collapse_key 下已经有未读行了。

        有的人这次不该加会话数 —— 徽标数的是会话不是行（一篇被评论 12 次的文档算 1 个）。
        只有 collapse_key 非空时才走到这里；绝大多数通知（待办、导入完成、安全告警）
        collapse_key 是 NULL，两个计数器一起加，不付这次查询的成本。
        """
        if not user_ids:
            return set()
        stmt = (
            select(NotifyInbox.user_id)
            .where(
                NotifyInbox.user_id.in_(set(user_ids)),
                NotifyInbox.collapse_key == collapse_key,
                NotifyInbox.msg_id != exclude_msg_id,
                NotifyInbox.read_time.is_(None),
                NotifyInbox.dismiss_time.is_(None),
            )
            .with_for_update()
        )
        return set((await self._session.scalars(stmt)).all())

    async def recount(self, user_id: int) -> tuple[int, int]:
        """重算两个未读数。对账任务用，返回 (行数, 会话数)。

        会话数 = collapse_key 为空的行各算一个 + 非空的按 key 去重。
        """
        rows = (
            await self._session.execute(
                select(NotifyInbox.collapse_key, func.count())
                .where(
                    NotifyInbox.user_id == user_id,
                    NotifyInbox.read_time.is_(None),
                    NotifyInbox.dismiss_time.is_(None),
                )
                .group_by(NotifyInbox.collapse_key)
            )
        ).all()
        total = sum(int(count) for _, count in rows)
        threads = sum(int(count) if key is None else 1 for key, count in rows)
        return total, threads

    async def set_counts(self, user_id: int, *, rows: int, threads: int) -> None:
        await self._session.execute(
            update(NotifyCursor)
            .where(NotifyCursor.user_id == user_id)
            .values(unread_count=rows, unread_thread_count=threads)
        )

    async def all_user_ids(self, *, after: int | None, limit: int) -> list[int]:
        """对账任务分块扫游标行。"""
        stmt = select(NotifyCursor.user_id)
        if after is not None:
            stmt = stmt.where(NotifyCursor.user_id > after)
        stmt = stmt.order_by(NotifyCursor.user_id).limit(limit)
        return list((await self._session.scalars(stmt)).all())

    async def advance_bcast(self, user_id: int, seq: int) -> None:
        """推进全员公告已读水位。只能往前，不能倒退。"""
        await self._session.execute(
            update(NotifyCursor)
            .where(NotifyCursor.user_id == user_id, NotifyCursor.bcast_read_seq < seq)
            .values(bcast_read_seq=seq)
        )


# --- 消息 -------------------------------------------------------------------

_MSG_SORT_COLUMNS = {
    "msgId": NotifyMsg.id,
    "title": NotifyMsg.title,
    "category": NotifyMsg.category,
    "status": NotifyMsg.status,
    "createTime": NotifyMsg.created_at,
    "publishTime": NotifyMsg.publish_time,
}


class MsgRepository:
    """消息内容的读写。租户条件由 scoping 自动补（NotifyMsg 是 TenantScoped）。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, msg_id: int) -> NotifyMsg | None:
        return await self._session.get(NotifyMsg, msg_id)

    async def find_for_worker(self, msg_id: int) -> NotifyMsg | None:
        """后台任务用：不带租户上下文也能取到。

        scoping 在租户上下文为空时一个条件都不补，所以这里和 find_by_id 是同一条语句 ——
        分成两个方法是为了让调用处看得出"这次是跨租户读"，别让人以为忘了设上下文。
        """
        return await self._session.get(NotifyMsg, msg_id)

    async def add(self, msg: NotifyMsg) -> None:
        self._session.add(msg)
        await self._session.flush()

    async def page(self, criteria: MsgCriteria, window: PageWindow) -> PageResult[NotifyMsg]:
        stmt = select(NotifyMsg)
        if criteria.title:
            stmt = stmt.where(NotifyMsg.title.contains(criteria.title, autoescape=True))
        if criteria.category is not None:
            stmt = stmt.where(NotifyMsg.category == criteria.category.value)
        if criteria.status is not None:
            stmt = stmt.where(NotifyMsg.status == criteria.status.value)
        if criteria.create_by is not None:
            stmt = stmt.where(NotifyMsg.create_by == criteria.create_by)
        if criteria.created_from is not None and criteria.created_to is not None:
            stmt = stmt.where(
                NotifyMsg.created_at.between(criteria.created_from, criteria.created_to)
            )
        stmt = apply_sort(
            stmt,
            criteria.sort,
            columns=_MSG_SORT_COLUMNS,
            tiebreak_field="msgId",
            tiebreak_direction=SortDirection.DESC,
            default=(NotifyMsg.id.desc(),),
        )
        return await paginate_scalars(self._session, stmt, window)

    async def claim_fanout(self, msg_id: int) -> bool:
        """把 fanout_state 从 pending 抢到 running。抢到返回 True。

        乐观抢占而不是先查后改：两个 worker 同时领到同一条消息时，只有一个 UPDATE 能命中，
        另一个 rowcount=0 直接退出。先查后改中间有窗口，两个都会往下跑。
        """
        stmt = (
            update(NotifyMsg)
            .where(NotifyMsg.id == msg_id, NotifyMsg.fanout_state == FanoutState.PENDING.value)
            .values(fanout_state=FanoutState.RUNNING.value)
        )
        return bool(affected_rows(await self._session.execute(stmt)))

    async def set_fanout_cursor(self, msg_id: int, cursor: int) -> None:
        await self._session.execute(
            update(NotifyMsg).where(NotifyMsg.id == msg_id).values(fanout_cursor=cursor)
        )

    async def finish_fanout(self, msg_id: int) -> None:
        await self._session.execute(
            update(NotifyMsg)
            .where(NotifyMsg.id == msg_id)
            .values(fanout_state=FanoutState.DONE.value)
        )

    async def next_bcast_seq(self, tenant_id: str) -> int:
        """本租户下一个全员公告序号。

        锁住本租户已发布公告的最大值那一行来串行化。公告发布是人工操作、极其罕见，
        用一把粗锁换掉"两个并发发布拿到同一个号"完全划算 —— MySQL 没有 advisory lock，
        这是最省事的等价做法。
        """
        stmt = select(func.coalesce(func.max(NotifyMsg.bcast_seq), 0)).where(
            NotifyMsg.tenant_id == tenant_id
        )
        if self._session.bind is not None and self._session.bind.dialect.name != "sqlite":
            stmt = stmt.with_for_update()
        return int(await self._session.scalar(stmt) or 0) + 1

    async def bcast_feed(
        self, tenant_id: str, user_id: int, after_seq: int, limit: int
    ) -> list[NotifyMsg]:
        """全员公告的读扩散 feed。

        谓词里没有"这条是否命中我"——全员受众时那个判断恒真，这正是只让 ALL 走读扩散的
        原因。允许 roles/depts 读扩散的话，这里要带用户的角色和部门树做集合运算，
        而且用户换部门后历史公告的可见性会变成一个说不清的问题。
        """
        already = select(NotifyBcastState.msg_id).where(
            NotifyBcastState.user_id == user_id,
            or_(
                NotifyBcastState.read_time.is_not(None),
                NotifyBcastState.dismiss_time.is_not(None),
            ),
        )
        stmt = (
            select(NotifyMsg)
            .where(
                NotifyMsg.tenant_id == tenant_id,
                NotifyMsg.bcast_seq.is_not(None),
                NotifyMsg.bcast_seq > after_seq,
                NotifyMsg.status == MsgStatus.PUBLISHED.value,
                or_(NotifyMsg.expire_time.is_(None), NotifyMsg.expire_time > _now()),
                NotifyMsg.id.not_in(already),
            )
            .order_by(NotifyMsg.bcast_seq)
            .limit(limit)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_by_ref(self, tenant_id: str, ref_type: str, ref_id: str) -> list[int]:
        """按业务对象坐标反查消息 id。业务系统回写处理态时用。"""
        stmt = select(NotifyMsg.id).where(
            NotifyMsg.tenant_id == tenant_id,
            NotifyMsg.ref_type == ref_type,
            NotifyMsg.ref_id == ref_id,
        )
        return list((await self._session.scalars(stmt)).all())

    async def revisions_of(self, msg_id: int) -> list[NotifyMsgRevision]:
        """修订历史，新的在前。

        存的是**前值**，所以第 N 条记录回答的是"第 N 版当时长什么样"。公告是有法律效力的
        东西，"我当时收到的是哪个版本"会被追究。
        """
        stmt = (
            select(NotifyMsgRevision)
            .where(NotifyMsgRevision.msg_id == msg_id)
            .order_by(NotifyMsgRevision.revision.desc())
        )
        return list((await self._session.scalars(stmt)).all())

    async def delete_draft(self, msg_id: int) -> int:
        """物理删草稿。只有草稿能删 —— 已发布的走撤回，那是状态不是删除。"""
        from sqlalchemy import delete

        stmt = delete(NotifyMsg).where(
            NotifyMsg.id == msg_id,
            NotifyMsg.status.in_([MsgStatus.DRAFT.value, MsgStatus.SCHEDULED.value]),
        )
        return affected_rows(await self._session.execute(stmt)) or 0

    async def mark_bcast_state(
        self, user_id: int, msg_id: int, *, read: bool = False, dismissed: bool = False
    ) -> None:
        """惰性写全员公告的已读/移除态。只有用户真的操作过才插行。"""
        values: dict[str, Any] = {"user_id": user_id, "msg_id": msg_id}
        if read:
            values["read_time"] = _now()
        if dismissed:
            values["dismiss_time"] = _now()
        stmt = _on_conflict_nothing(
            self._session, NotifyBcastState, [values], ["user_id", "msg_id"]
        )
        await self._session.execute(stmt)
        # 已存在时上面那条是空操作，补一次 UPDATE 把新状态写上
        update_values = {k: v for k, v in values.items() if k not in ("user_id", "msg_id")}
        if update_values:
            await self._session.execute(
                update(NotifyBcastState)
                .where(
                    NotifyBcastState.user_id == user_id,
                    NotifyBcastState.msg_id == msg_id,
                )
                .values(**update_values)
            )


# --- 事件 -------------------------------------------------------------------


class EventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_if_new(self, event: dict) -> bool:
        """幂等插入。已存在返回 False。

        全系统唯一的幂等保证就是 uq(tenant_id, dedupe_key) 这个索引。应用层不许再写
        "先查有没有"——那是 check-then-act，两个 worker 同时消费同一条事件就各插一条。
        """
        stmt = _on_conflict_nothing(
            self._session, NotifyEvent, [event], ["tenant_id", "dedupe_key"]
        )
        return bool(affected_rows(await self._session.execute(stmt)))

    async def find_by_id(self, event_id: int) -> NotifyEvent | None:
        return await self._session.get(NotifyEvent, event_id)


# --- 到期任务 ---------------------------------------------------------------


class TaskRepository:
    """到期任务的读写。这张表兼做发件箱、延迟队列和周期任务触发器。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def active_keys(self, keys: Collection[str]) -> set[str]:
        """启动时保留已排期或正在执行的周期任务。"""
        stmt = select(NotifyTask.dedupe_key).where(
            NotifyTask.dedupe_key.in_(keys),
            NotifyTask.state.in_([TaskState.PENDING.value, TaskState.SENT.value]),
        )
        return set(await self._session.scalars(stmt))

    async def upsert(self, task: dict) -> None:
        """按 dedupe_key 排一个任务；已存在就改期并重置为待处理。

        **这个 upsert 是定时发布正确性的关键。** 没有它的话，管理员改 3 次发布时间就排出
        3 个任务，公告发 3 次 —— 而这个 bug 只出现在"改期"这条不常测的路径上。
        """
        payload = dict(task)
        stmt: Insert
        if self._session.bind is not None and self._session.bind.dialect.name == "sqlite":
            sqlite_stmt = sqlite_insert(NotifyTask).values(payload)
            stmt = sqlite_stmt.on_conflict_do_update(
                index_elements=["dedupe_key"],
                set_={
                    "fire_at": payload["fire_at"],
                    "payload": payload["payload"],
                    "state": TaskState.PENDING.value,
                    "attempts": 0,
                    "locked_by": None,
                    "locked_at": None,
                },
            )
        else:
            mysql_stmt = mysql_insert(NotifyTask).values(payload)
            stmt = mysql_stmt.on_duplicate_key_update(
                fire_at=mysql_stmt.inserted.fire_at,
                payload=mysql_stmt.inserted.payload,
                state=TaskState.PENDING.value,
                attempts=0,
                locked_by=None,
                locked_at=None,
            )
        await self._session.execute(stmt)

    async def claim_due(self, *, instance_id: str, limit: int) -> list[NotifyTask]:
        """领取到期任务。

        MySQL 8 用 FOR UPDATE SKIP LOCKED —— 这是多实例天然分工的关键，每个实例都跑
        relay，各领各的，不需要选主。sqlite 整库串行，不需要也不支持。
        """
        stmt = (
            select(NotifyTask)
            .where(NotifyTask.state == TaskState.PENDING.value, NotifyTask.fire_at <= _now())
            .order_by(NotifyTask.fire_at)
            .limit(limit)
        )
        if self._session.bind is not None and self._session.bind.dialect.name != "sqlite":
            stmt = stmt.with_for_update(skip_locked=True)
        tasks = list((await self._session.scalars(stmt)).all())
        if not tasks:
            return []
        await self._session.execute(
            update(NotifyTask)
            .where(NotifyTask.id.in_([t.id for t in tasks]))
            .values(
                state=TaskState.SENT.value,
                attempts=NotifyTask.attempts + 1,
                locked_by=instance_id,
                locked_at=_now(),
            )
        )
        return tasks

    async def mark_done(self, task_id: int) -> None:
        """只确认仍在执行的任务，保留已撤回或已重排的状态。"""
        await self._session.execute(
            update(NotifyTask)
            .where(NotifyTask.id == task_id, NotifyTask.state == TaskState.SENT.value)
            .values(state=TaskState.DONE.value)
        )

    async def mark_failed(self, task_id: int, error: str, *, retry_at: datetime | None) -> None:
        """执行失败：能重试就改期回 pending，用尽次数就进死信。"""
        values: dict = {"last_error": error[:2000]}
        if retry_at is None:
            values["state"] = TaskState.DEAD.value
        else:
            values["state"] = TaskState.PENDING.value
            values["fire_at"] = retry_at
            values["locked_by"] = None
            values["locked_at"] = None
        await self._session.execute(
            update(NotifyTask).where(NotifyTask.id == task_id).values(**values)
        )

    async def cancel_by_prefix(self, prefix: str) -> int:
        """按 dedupe_key 前缀取消待处理任务。撤回消息时要取消它的重试和后续投递。"""
        stmt = (
            update(NotifyTask)
            .where(
                NotifyTask.dedupe_key.startswith(prefix),
                NotifyTask.state.in_([TaskState.PENDING.value, TaskState.SENT.value]),
            )
            .values(state=TaskState.CANCELLED.value)
        )
        return affected_rows(await self._session.execute(stmt)) or 0

    async def reclaim_stuck(self, *, older_than: datetime) -> int:
        """回收卡死的任务。

        进程被 kill 时 state='sent' 的行会永远卡住 —— relay 已经 kiq 出去了，但执行它的
        worker 没了。这是"表当队列"相比现成队列唯一多出来的手工活，换来的是卡住的任务在表里
        看得见（locked_by 记了实例 id），而队列里丢失的任务要翻 worker 日志。

        阈值必须大于最长任务的执行时间（大受众扇出可能几分钟），否则正在跑的会被重复投递。
        重跑安全的前提是任务本身幂等 —— 扇出靠 PK(user_id, msg_id)，投递靠 uq(...)。
        """
        stmt = (
            update(NotifyTask)
            .where(NotifyTask.state == TaskState.SENT.value, NotifyTask.locked_at < older_than)
            .values(
                state=TaskState.PENDING.value,
                locked_by=None,
                locked_at=None,
                last_error="sent 超时未完成，重新排队",
            )
        )
        return affected_rows(await self._session.execute(stmt)) or 0

    async def purge_finished(self, *, older_than: datetime, limit: int) -> int:
        """清理已完成/已取消的行。

        retry_delivery、ingest_event 这类一次性 key 的行会持续累积，不清的话
        ix(state, fire_at) 的体积会一直长（虽然扫描被 state 前缀挡住了）。
        """
        ids = list(
            (
                await self._session.scalars(
                    select(NotifyTask.id)
                    .where(
                        NotifyTask.state.in_([TaskState.DONE.value, TaskState.CANCELLED.value]),
                        NotifyTask.created_at < older_than,
                    )
                    .limit(limit)
                )
            ).all()
        )
        if not ids:
            return 0
        from sqlalchemy import delete

        await self._session.execute(delete(NotifyTask).where(NotifyTask.id.in_(ids)))
        return len(ids)


# --- 投递 -------------------------------------------------------------------


class DeliveryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_batch(self, rows: list[dict]) -> int:
        """批量建投递记录。唯一键 (msg_id, user_id, channel, revision) 保证幂等。

        revision 在唯一键里是必须的：消息修订后勾"重新提醒"要能重发，没有 revision 的话
        第二封邮件会撞键被吞掉 —— 不报错，但邮件不会发第二次，发布者以为通知到了。
        """
        if not rows:
            return 0
        stmt = _on_conflict_nothing(
            self._session, NotifyDelivery, rows, ["msg_id", "user_id", "channel", "revision"]
        )
        return affected_rows(await self._session.execute(stmt)) or 0

    async def lock_for_send(self, delivery_id: int, attempt: int) -> NotifyDelivery | None:
        """同一轮重投串行检查状态，旧指令不能消费新一轮的发送资格。"""
        return await self._session.scalar(
            select(NotifyDelivery)
            .where(
                NotifyDelivery.id == delivery_id,
                NotifyDelivery.state == DeliveryState.SENDING.value,
                NotifyDelivery.attempts == attempt,
            )
            .with_for_update()
        )

    async def claim_pending(self, *, limit: int) -> list[NotifyDelivery]:
        """relay 领取到期投递，和写入对应的任务在同一事务里完成。"""
        stmt = (
            select(NotifyDelivery)
            .where(
                NotifyDelivery.state.in_([DeliveryState.PENDING.value, DeliveryState.FAILED.value]),
                NotifyDelivery.next_retry_at <= _now(),
            )
            .order_by(NotifyDelivery.next_retry_at)
            .limit(limit)
        )
        if self._session.bind is not None and self._session.bind.dialect.name != "sqlite":
            stmt = stmt.with_for_update(skip_locked=True)
        rows = list((await self._session.scalars(stmt)).all())
        if rows:
            await self._session.execute(
                update(NotifyDelivery)
                .where(NotifyDelivery.id.in_([r.id for r in rows]))
                .values(state=DeliveryState.SENDING.value, attempts=NotifyDelivery.attempts + 1)
            )
        return rows

    async def mark_sent(self, delivery_id: int, provider_id: str) -> None:
        await self._session.execute(
            update(NotifyDelivery)
            .where(NotifyDelivery.id == delivery_id)
            .values(
                state=DeliveryState.SENT.value,
                provider_id=provider_id,
                finish_time=_now(),
                last_error=None,
            )
        )

    async def mark_failed(self, delivery_id: int, error: str, *, retry_at: datetime | None) -> None:
        values: dict = {"last_error": error[:2000]}
        if retry_at is None:
            values["state"] = DeliveryState.DEAD.value
            values["finish_time"] = _now()
        else:
            values["state"] = DeliveryState.FAILED.value
            values["next_retry_at"] = retry_at
        await self._session.execute(
            update(NotifyDelivery).where(NotifyDelivery.id == delivery_id).values(**values)
        )

    async def cancel_pending_of(self, msg_id: int) -> int:
        """撤回消息时取消它还没发出去的投递。

        不做这个的话，撤回之后邮件还在慢慢往外发 —— 而已经发出去的那些是撤不回来的，
        能少发一封就少一封。
        """
        stmt = (
            update(NotifyDelivery)
            .where(
                NotifyDelivery.msg_id == msg_id,
                NotifyDelivery.state.in_(
                    [
                        DeliveryState.PENDING.value,
                        DeliveryState.FAILED.value,
                        DeliveryState.SENDING.value,
                    ]
                ),
            )
            .values(state=DeliveryState.CANCELLED.value, finish_time=_now())
        )
        return affected_rows(await self._session.execute(stmt)) or 0


# --- 偏好 -------------------------------------------------------------------


class PreferenceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def of_user(self, user_id: int) -> dict[tuple[str, str], str]:
        """取用户改过的那些偏好项。稀疏存储 —— 没有行就用默认矩阵。"""
        rows = (
            await self._session.execute(
                select(
                    NotifyPreference.intent, NotifyPreference.channel, NotifyPreference.state
                ).where(NotifyPreference.user_id == user_id)
            )
        ).all()
        return {(intent, channel): state for intent, channel, state in rows}

    async def of_users(self, user_ids: Collection[int]) -> dict[int, dict[tuple[str, str], str]]:
        """批量取。扇出时一次把这一块人的偏好查齐，不逐个去问。"""
        if not user_ids:
            return {}
        rows = (
            await self._session.execute(
                select(
                    NotifyPreference.user_id,
                    NotifyPreference.intent,
                    NotifyPreference.channel,
                    NotifyPreference.state,
                ).where(NotifyPreference.user_id.in_(set(user_ids)))
            )
        ).all()
        out: dict[int, dict[tuple[str, str], str]] = {}
        for user_id, intent, channel, state in rows:
            out.setdefault(user_id, {})[(intent, channel)] = state
        return out

    async def put(self, user_id: int, intent: str, channel: str, state: str) -> None:
        values = {
            "user_id": user_id,
            "intent": intent,
            "channel": channel,
            "state": state,
            "updated_at": _now(),
        }
        stmt: Insert
        if self._session.bind is not None and self._session.bind.dialect.name == "sqlite":
            sqlite_stmt = sqlite_insert(NotifyPreference).values(values)
            stmt = sqlite_stmt.on_conflict_do_update(
                index_elements=["user_id", "intent", "channel"],
                set_={"state": state, "updated_at": values["updated_at"]},
            )
        else:
            mysql_stmt = mysql_insert(NotifyPreference).values(values)
            stmt = mysql_stmt.on_duplicate_key_update(state=state, updated_at=values["updated_at"])
        await self._session.execute(stmt)


__all__ = [
    "CursorRepository",
    "DeliveryRepository",
    "EventRepository",
    "InboxRepository",
    "MsgRepository",
    "PreferenceRepository",
    "TaskRepository",
]

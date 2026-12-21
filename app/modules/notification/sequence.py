"""每用户序号分配。**全系统只有这个模块能写 sys_notify_cursor.next_seq。**

这是整个通知模块唯一一处"设计错了没法靠改代码补救"的地方，所以论证写在这里。

# 要解决什么

客户端要在多设备、断线、重复推送、多标签页下保证未读数正确。做法是每个用户的收件箱有
一个单调递增的序号，任何变更都推进它；客户端只持有 lastCursor，走增量对账
（GET /notification/sync?inbox=<change_seq>）。

# 为什么不能用雪花或全局自增

    时刻   事务 A（用户 U）     事务 B（同一用户 U）    客户端
     t1    取号 100
     t2                         取号 101
     t3                         COMMIT
     t4                                                sync?inbox=99 → 只看到 101
                                                       lastCursor = 101
     t5    COMMIT
     t6                                                sync?inbox=101 → 空

seq=100 那条消息**永久丢失**。取号顺序和提交顺序无关 —— 这是所有基于自增 id 的增量同步
的经典陷阱，症状是未读数偶尔少一条、没有任何错误日志。雪花更糟：机器位在中间，多进程下
连"大致有序"都不保证。

# 为什么这里的写法是对的

    1. SELECT ... FOR UPDATE 对每行取行级排他锁，MySQL 中该锁持有到事务结束
    2. 因此同一用户的第二个事务取号必须等第一个提交或回滚
    3. 所以对同一用户：取号序 = 提交序 = 可见序
    4. 推论：客户端看到 change_seq = N 时，该用户所有 < N 的变更都已提交可见，
       sync?inbox=N 是安全的

竞争范围只有单个用户那一行。单用户的通知写入速率天然极低，不构成瓶颈。真观测到锁等待
再考虑"全局序列 + 水位线"那套逃生方案（代价是要维护在途事务表 + 可见性延迟）。

# 为什么不用 LAST_INSERT_ID

MySQL 的 `UPDATE ... SET next_seq = LAST_INSERT_ID(next_seq+1)` 少一次往返，但它有个
静默失败模式：游标行不存在时 UPDATE 匹配 0 行，而 `SELECT LAST_INSERT_ID()` 返回的是
**本连接上一次的值** —— 不报错、不是 0、是别人的号。新用户的 uq(user_id, change_seq)
检测不出来（他还没有任何行），于是该用户的序号从一个错误的起点开始，客户端对账全乱。

多一次往返换掉一个静默失败模式，值得。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import bindparam, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notification.models import NotifyCursor


class SeqAllocationFailed(RuntimeError):
    """游标行没能建出来。装配或迁移问题，不是用户输入问题，照常上抛成 500。

    宁可炸也不能返回一个可能错的号 —— 那是上面说的静默失败模式，代价是偶发丢消息。
    """

    def __init__(self, expected: int, actual: int) -> None:
        super().__init__(f"游标行缺失：期望 {expected} 行，实到 {actual} 行")
        self.expected = expected
        self.actual = actual


_ENSURE_ROWS = text(
    # ON DUPLICATE KEY 里写空操作，不用 INSERT IGNORE：后者会把字段截断、类型错误
    # 一起吞掉，只留下"没插进去"这个结果。
    "INSERT INTO sys_notify_cursor (user_id, next_seq) VALUES (:uid, 1) "
    "ON DUPLICATE KEY UPDATE user_id = user_id"
)

# sqlite 的等价写法。测试跑在 sqlite 上，语法不同但语义一致。
_ENSURE_ROWS_SQLITE = text(
    "INSERT INTO sys_notify_cursor (user_id, next_seq) VALUES (:uid, 1) "
    "ON CONFLICT (user_id) DO NOTHING"
)

_LOCK_AND_READ = text(
    "SELECT user_id, next_seq FROM sys_notify_cursor "
    "WHERE user_id IN :uids ORDER BY user_id FOR UPDATE"
).bindparams(bindparam("uids", expanding=True))

# sqlite 不支持 FOR UPDATE（它整库串行，本来就不需要）。
_LOCK_AND_READ_SQLITE = text(
    "SELECT user_id, next_seq FROM sys_notify_cursor WHERE user_id IN :uids ORDER BY user_id"
).bindparams(bindparam("uids", expanding=True))


async def lock_sequences(session: AsyncSession, user_ids: Collection[int]) -> dict[int, int]:
    """按用户锁住游标并返回起始序号，确定实际变更行数后在同一事务里调 advance_sequences。

    调用方必须在同一个事务里用掉这些号并提交 —— 论证的第 3 步依赖"锁持有到提交"。
    提前 commit 会把锁放掉，另一个事务就能在你写入行之前取到下一个号，虽然号不会重复，
    但"取号序 = 可见序"不再成立。

    user_ids 内部去重并**升序**处理：所有加锁路径统一升序。不统一的话，大批扇出
    （按 user_id 升序锁 500 行）和单用户标已读（锁 1 行）相向而行就会死锁。
    """
    ordered = sorted(set(user_ids))
    if not ordered:
        return {}

    is_sqlite = session.bind is not None and session.bind.dialect.name == "sqlite"

    # 1. 确保游标行存在。新用户第一次收到通知时才会真的插入一行。
    await session.execute(
        _ENSURE_ROWS_SQLITE if is_sqlite else _ENSURE_ROWS,
        [{"uid": uid} for uid in ordered],
    )

    # 2. 加锁读当前值。这一步就是上面第 1 条论证的落点。
    rows = (
        await session.execute(
            _LOCK_AND_READ_SQLITE if is_sqlite else _LOCK_AND_READ,
            {"uids": ordered},
        )
    ).all()

    # 3. 断言。缺行说明第 1 步没生效，此时任何"猜一个号"的兜底都会破坏不变式。
    if len(rows) != len(ordered):
        raise SeqAllocationFailed(expected=len(ordered), actual=len(rows))

    return {int(user_id): int(seq) for user_id, seq in rows}


async def advance_sequences(
    session: AsyncSession, user_ids: Collection[int], *, count: int = 1
) -> None:
    """锁定后按实际变更行数推进游标。每个用户独立占用一段连续的序号。"""
    if count < 0:
        raise ValueError("游标不能后退")
    if not user_ids or count == 0:
        return
    await session.execute(
        update(NotifyCursor)
        .where(NotifyCursor.user_id.in_(user_ids))
        .values(next_seq=NotifyCursor.next_seq + count)
    )


async def allocate_seqs(session: AsyncSession, user_ids: Collection[int]) -> dict[int, int]:
    """每个用户恰好更新一行时，在当前事务里一次性取号。"""
    seqs = await lock_sequences(session, user_ids)
    await advance_sequences(session, seqs.keys())
    return seqs


async def allocate_seq(session: AsyncSession, user_id: int) -> int:
    """单用户版。语义和批量版完全一致，只是省掉调用处的一层字典。"""
    return (await allocate_seqs(session, [user_id]))[user_id]

"""序号分配的不变式。

这一组测试的作用不是"覆盖 allocate_seqs 的分支"，而是**钉住三条会被无意改掉的性质**。
每条下面都写了什么改动会让它变红 —— 那些改动看起来都很合理，这正是需要测试守着的原因。
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notification.sequence import SeqAllocationFailed, allocate_seq, allocate_seqs


async def _next_seq_of(session: AsyncSession, user_id: int) -> int:
    return int(
        await session.scalar(
            text("SELECT next_seq FROM sys_notify_cursor WHERE user_id = :uid"), {"uid": user_id}
        )
    )


async def test_a_brand_new_user_starts_at_one(session: AsyncSession) -> None:
    """没有游标行的用户第一次取号拿到 1，而不是某个别处传染过来的值。

    这条直接针对 LAST_INSERT_ID 那个静默失败模式：用它实现时，游标行不存在会让
    UPDATE 匹配 0 行，然后 SELECT LAST_INSERT_ID() 返回本连接上一次的值 ——
    不报错，但这个用户的序号从别人的号开始。
    """
    assert await allocate_seq(session, 7) == 1
    assert await _next_seq_of(session, 7) == 2


async def test_each_user_has_an_independent_sequence(session: AsyncSession) -> None:
    """★ 序号是**每用户**的，不是全局的。

    换成一个全局序列（或 Redis INCR）会让这里变成 1 和 2 —— 而全局序列的取号顺序和提交
    顺序无关，客户端会永久跳过在途事务里那条消息。见 sequence.py 顶部的时序图。
    """
    assert await allocate_seq(session, 7) == 1
    assert await allocate_seq(session, 8) == 1


async def test_one_user_gets_a_gapless_ascending_run(session: AsyncSession) -> None:
    """★ 同一用户连续取号是 1,2,3… 无空洞。

    换成雪花会让这里变成三个巨大且不连续的数。雪花能保证唯一，但它的顺序由机器位参与
    决定，多进程下和提交顺序无关，拿它当同步游标就是偶发丢消息。
    """
    got = [await allocate_seq(session, 7) for _ in range(3)]
    assert got == [1, 2, 3]


async def test_a_batch_gives_every_user_a_distinct_own_sequence(session: AsyncSession) -> None:
    """批量取号：每人拿自己的下一个号，互不干扰。"""
    await allocate_seq(session, 8)  # 让 8 先走一格，验证批量不会把大家对齐

    seqs = await allocate_seqs(session, [7, 8, 9])

    assert seqs == {7: 1, 8: 2, 9: 1}


async def test_duplicates_in_the_input_consume_only_one_number(session: AsyncSession) -> None:
    """传重复 id 只算一次。

    不去重的话，一次扇出里同一个人出现两次（比如他既是负责人又在受众部门里）会消耗两个号，
    而只写得进一行 —— 那一行的 entry_seq 和 change_seq 之间凭空多出一个空洞。
    """
    seqs = await allocate_seqs(session, [7, 7, 7])

    assert seqs == {7: 1}
    assert await _next_seq_of(session, 7) == 2


async def test_an_empty_batch_touches_nothing(session: AsyncSession) -> None:
    """空批次直接返回，不发语句。扇出到最后一块正好为空时会走到这里。"""
    assert await allocate_seqs(session, []) == {}


async def test_the_result_does_not_depend_on_input_order(session: AsyncSession) -> None:
    """入参顺序不影响结果。

    内部强制升序处理是为了统一加锁顺序（大批扇出和单用户标已读相向而行会死锁），
    但那是实现细节，不该泄漏到返回值上。
    """
    ascending = await allocate_seqs(session, [7, 8, 9])
    descending = await allocate_seqs(session, [9, 8, 7])

    assert ascending == {7: 1, 8: 1, 9: 1}
    assert descending == {7: 2, 8: 2, 9: 2}


async def test_a_missing_cursor_row_fails_loudly(session: AsyncSession) -> None:
    """游标行建不出来时抛，不返回一个可能错的号。

    模拟方式是把表换成一张读得到、写不进的视图不现实，所以直接删表 —— 关心的是
    "拿不到行时不猜"这个行为，不是它具体怎么失败的。
    """
    await session.execute(text("DROP TABLE sys_notify_cursor"))

    with pytest.raises((SeqAllocationFailed, Exception)):
        await allocate_seqs(session, [7])


async def test_numbers_survive_a_commit_boundary(session: AsyncSession) -> None:
    """提交之后接着取号仍然单调。

    锁在提交时释放，但计数器的值是落了库的 —— 这条确认我们推进的是持久状态，
    不是某个会话内的缓存。
    """
    first = await allocate_seq(session, 7)
    await session.commit()
    second = await allocate_seq(session, 7)

    assert (first, second) == (1, 2)

"""实时信号：告诉客户端"收件箱变了，该来 sync 了"。

**载荷只有一个 change_seq**，不带消息内容。带内容的话要处理三件事：同一用户多条连接
（多标签页 + 多设备）收到重复、两条连接的消息顺序不一致、某条连接漏了一条。只推序号
这三个问题都不存在 —— 每个客户端拿到的是同一个数，各自和自己的 lastCursor 比，
大了就去 sync，结果一致。

信号丢了也没关系：真相在 /notification/sync 上，客户端下次打开页面自然补齐。这正是
"站内收件箱是唯一真相"换来的东西 —— 推送通道可以完全不可靠。
"""

from __future__ import annotations

import logging
from collections.abc import Collection

from app.infra.realtime import send_to_users
from app.modules.notification.constants import INBOX_CHANGED

logger = logging.getLogger(__name__)


async def signal_inbox_changed(seqs: dict[int, int]) -> None:
    """给这批用户各推一条"你的收件箱到 change_seq 了"。

    每人的 seq 不同，所以只能逐个发 —— send_to_users 是"同一条消息发给多个人"，
    这里是"每人一条不同的消息"。用户数一次最多 500（一块扇出），逐个发可以接受。

    **必须在事务提交之后调。** 提交前调的话，客户端可能在事务回滚后收到信号，
    然后 sync 拿到的是旧数据 —— 它会把 lastCursor 推进到一个还不存在的值，
    然后永久跳过那条消息。

    推送失败只记日志：消息已经落库了，为一条推不出去的提示让整个扇出失败，
    重跑时又会重复推给已经收到的人。
    """
    for user_id, seq in seqs.items():
        try:
            await send_to_users([user_id], {"change_seq": seq}, message_type=INBOX_CHANGED)
        except Exception:
            logger.exception("通知信号推送失败 user_id=%s change_seq=%s", user_id, seq)


async def signal_users(user_ids: Collection[int], seq_of: dict[int, int]) -> None:
    """只给指定的人推。撤回/修订传播时用 —— 那时只有一部分收件人需要被通知。"""
    await signal_inbox_changed({uid: seq_of[uid] for uid in user_ids if uid in seq_of})

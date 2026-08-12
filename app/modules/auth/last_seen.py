"""活跃时间的写入节流。

`AUTH_TRACK_LAST_SEEN` 开着时，通过鉴权的请求本来每个都要往 redis 写一次最近活跃时间，这是
整套会话机制里唯一按请求量花钱的地方。节流把它从"随请求量线性增长"压成一个常数上界：一台
设备每个窗口最多写一次。

判定放进程内存。放 redis 的话得先把上次写入时刻读回来才知道该不该写，而那次读正是想省掉的
那次往返。代价是每个进程各有一份记录，N 个进程的写入率上界因此是 N/窗口，仍然与请求量无关。
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import timedelta

from app.config import get_settings

# 每条记录是一个 sid 加一个浮点数，百来字节。撑满也就十几 MB，而在线会话数到这个量级之前
# 单进程早就先在别的地方顶不住了。
_DEFAULT_CAPACITY = 100_000


class LastSeenThrottle:
    """按设备记住最近一次把活跃时间写进 redis 的时刻，窗口内的请求不再写。

    只在请求路径上用。续签那条路不经过它：续签本来就要重写整条会话，活跃时间是顺带写下的，
    不额外花往返。
    """

    def __init__(
        self,
        window: timedelta,
        *,
        capacity: int = _DEFAULT_CAPACITY,
        # 默认取 time.monotonic 而不是墙上时钟：系统时间被校准到未来时，存下来的时刻会永远
        # 落在"未来"，窗口从此不再到期，活跃时间就此停止更新。
        # 换掉它是为了让测试能推进时间，等真的过完一个窗口没法测。
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._window = window.total_seconds()
        self._capacity = capacity
        self._clock = clock
        self._written: OrderedDict[str, float] = OrderedDict()

    def should_write(self, sid: str) -> bool:
        """这台设备现在该不该写活跃时间。

        返回 True 的同时就把这次记下了，所以调用方必须真的去写。写失败不重试，等下一个窗口。
        活跃时间丢一次的后果只是在线列表上这一列旧几秒。
        """
        now = self._clock()
        last = self._written.get(sid)
        if last is not None and now - last < self._window:
            self._written.move_to_end(sid)
            return False

        self._written[sid] = now
        self._written.move_to_end(sid)
        while len(self._written) > self._capacity:
            # 淘汰最久没来过的那台。被淘汰的设备下次来只是多写一次 redis。
            self._written.popitem(last=False)
        return True

    def forget(self, sid: str) -> None:
        """设备下线了，摘掉它的记录。sid 不会被复用，不摘也只是占个位置等着被淘汰。"""
        self._written.pop(sid, None)


_throttle: LastSeenThrottle | None = None


def get_last_seen_throttle() -> LastSeenThrottle | None:
    """进程级的节流器，窗口配成 0 时是 None，仓储那边退回每请求一写。

    惰性创建，让测试能在第一次使用前换掉它。
    """
    global _throttle
    if _throttle is not None:
        return _throttle

    seconds = get_settings().auth_last_seen_throttle_seconds
    if seconds <= 0:
        return None

    _throttle = LastSeenThrottle(timedelta(seconds=seconds))
    return _throttle


def set_last_seen_throttle(throttle: LastSeenThrottle | None) -> None:
    """测试用：换掉节流器，传 None 重置。

    进程内状态会跨测试泄漏。sid 每次登录都是新的，所以泄漏只在显式复用 sid 的测试里才看得
    出来：上一条测试写过的那个 sid 在下一条里会被判成"刚写过"。
    """
    global _throttle
    _throttle = throttle

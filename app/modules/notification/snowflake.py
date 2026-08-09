"""雪花 ID：41 位毫秒 + 10 位机器号 + 12 位序号。

**这不是 seq。** 两者都单调但保证完全不同，别混用：

    雪花     全局唯一、大致有序。用作主键。多进程下连"大致有序"都只是大致 —— 机器位在
             中间，两个进程同一毫秒发出的号大小关系由机器号决定，和时间无关。
    seq      每用户严格单调，且取号序 = 提交序 = 可见序。用作同步游标和列表排序。
             它必须来自数据库里的计数器行（sequence.py），拿雪花当它会静默丢消息。

机器号从 Redis 租：多进程（uvicorn --workers N + taskiq worker × M）下不能写死，也不能
按 hostname 算 —— 同一个 Pod 里的 6 个进程 hostname 一样。

租约会过期，所以**续租失败必须让进程退出**：租约过期意味着别的进程可能已经拿到同一个
机器号，继续发号就是重复主键。见 `WorkerIdLease._renew`。
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from contextlib import suppress

from app.infra.redis import PrefixedRedis

logger = logging.getLogger(__name__)

# 2026-01-01T00:00:00Z。选一个刚过去的时刻当纪元，41 位毫秒能用到 2095 年。
_EPOCH_MS = 1767225600000

_WORKER_ID_BITS = 10
_SEQUENCE_BITS = 12
_MAX_WORKER_ID = (1 << _WORKER_ID_BITS) - 1
_MAX_SEQUENCE = (1 << _SEQUENCE_BITS) - 1

# 机器号租约。global: 前缀是必须的：这个 key 和租户无关，而且申请它的时候（进程启动）
# 还没有任何租户上下文，不带前缀会被 PrefixedRedis 挂上"当前租户"那一段，
# 于是不同租户的请求各看到一份互不相干的机器号表，两个进程拿到同一个号。
_LEASE_KEY = "global:snowflake:worker:{worker_id}"
_LEASE_TTL_SECONDS = 60
_RENEW_INTERVAL_SECONDS = 20


class SnowflakeExhausted(RuntimeError):
    """一毫秒内发号超过 4096 个，且等到下一毫秒仍然如此。装配问题，不是用户输入问题。"""


class WorkerIdUnavailable(RuntimeError):
    """1024 个机器号全被占着。说明有大量进程没有正常释放租约，或者真的开了 1024 个进程。"""


class LeaseLost(RuntimeError):
    """续租失败。必须让进程退出 —— 别的进程可能已经拿到同一个机器号。"""


class SnowflakeGenerator:
    """一个进程一个实例。不是线程安全的，但整个应用是单线程事件循环，够用。

    时钟回拨的处理是**等**而不是抛：NTP 校时把时钟往回拨几毫秒是常态，为此让业务请求
    失败不划算。回拨超过 5 秒才抛 —— 那不是校时，是机器时间被人改了。
    """

    _MAX_CLOCK_DRIFT_MS = 5000

    def __init__(self, worker_id: int) -> None:
        if not 0 <= worker_id <= _MAX_WORKER_ID:
            raise ValueError(f"机器号必须在 0..{_MAX_WORKER_ID} 之间，收到 {worker_id}")
        self._worker_id = worker_id
        self._last_ms = -1
        self._sequence = 0

    @property
    def worker_id(self) -> int:
        return self._worker_id

    def next_id(self) -> int:
        now = self._now_ms()

        if now < self._last_ms:
            drift = self._last_ms - now
            if drift > self._MAX_CLOCK_DRIFT_MS:
                raise SnowflakeExhausted(f"时钟回拨 {drift}ms，超出容忍范围")
            # 小幅回拨：停在上一个时刻继续用序号，不发出比已发过的更小的 id
            now = self._last_ms

        if now == self._last_ms:
            self._sequence = (self._sequence + 1) & _MAX_SEQUENCE
            if self._sequence == 0:
                # 这一毫秒的 4096 个号用完了，自旋到下一毫秒
                now = self._wait_next_ms(self._last_ms)
        else:
            # 换毫秒了序号归零。不从随机值起是刻意的：分库分表按 id 取模时，
            # 固定从 0 起会让低位分布集中，但我们没有分表，可读性更重要。
            self._sequence = 0

        self._last_ms = now
        return (
            ((now - _EPOCH_MS) << (_WORKER_ID_BITS + _SEQUENCE_BITS))
            | (self._worker_id << _SEQUENCE_BITS)
            | self._sequence
        )

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    def _wait_next_ms(self, last_ms: int) -> int:
        now = self._now_ms()
        spins = 0
        while now <= last_ms:
            spins += 1
            if spins > 10_000:
                raise SnowflakeExhausted("自旋等待下一毫秒超时，时钟可能停了")
            now = self._now_ms()
        return now


class WorkerIdLease:
    """从 Redis 租一个机器号，心跳续租，退出释放。"""

    def __init__(self, redis: PrefixedRedis, *, instance_id: str) -> None:
        self._redis = redis
        self._instance_id = instance_id
        self._worker_id: int | None = None
        self._heartbeat: asyncio.Task[None] | None = None

    @property
    def worker_id(self) -> int:
        if self._worker_id is None:
            raise RuntimeError("还没有租到机器号，先 await acquire()")
        return self._worker_id

    async def acquire(self) -> int:
        """租一个空闲机器号。

        从随机位置开始扫而不是从 0 —— 同时拉起 6 个进程时都从 0 开抢，前几个位会连续
        打架，白跑几十次往返。随机起点让它们大概率一次命中。
        """
        start = secrets.randbelow(_MAX_WORKER_ID + 1)
        for offset in range(_MAX_WORKER_ID + 1):
            candidate = (start + offset) % (_MAX_WORKER_ID + 1)
            acquired = await self._redis.set(
                _LEASE_KEY.format(worker_id=candidate),
                self._instance_id,
                nx=True,
                ex=_LEASE_TTL_SECONDS,
            )
            if acquired:
                self._worker_id = candidate
                self._heartbeat = asyncio.create_task(
                    self._renew(), name=f"snowflake-lease:{candidate}"
                )
                logger.info(
                    "雪花机器号已租到 worker_id=%d instance_id=%s", candidate, self._instance_id
                )
                return candidate
        raise WorkerIdUnavailable(
            f"{_MAX_WORKER_ID + 1} 个机器号全被占用，检查是否有进程没有正常释放租约"
        )

    async def release(self) -> None:
        """停心跳并归还机器号。在 lifespan 的 finally 里调。

        只删自己那把：TTL 过期后别的进程可能已经拿走这个号，无条件 DEL 会把它的租约删掉，
        然后第三个进程也能拿到同一个号。
        """
        heartbeat, self._heartbeat = self._heartbeat, None
        if heartbeat is not None:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat

        worker_id, self._worker_id = self._worker_id, None
        if worker_id is None:
            return
        key = _LEASE_KEY.format(worker_id=worker_id)
        if await self._redis.get(key) == self._instance_id:
            await self._redis.delete(key)
        logger.info("雪花机器号已归还 worker_id=%d", worker_id)

    async def _renew(self) -> None:
        """续租直到被取消。

        续不上就**杀掉整个进程**，不是记个日志继续跑：租约丢了意味着别的进程可能已经
        拿到同一个机器号，继续发号会产生重复主键，而重复主键的症状是随机的插入失败和
        数据错乱，比进程重启难查一百倍。

        用 SIGTERM 而不是 sys.exit()：这里在后台任务里，exit 只会结束这个 task，
        uvicorn 照常服务。SIGTERM 走正常的 lifespan 关闭流程。
        """
        import os
        import signal

        key = _LEASE_KEY.format(worker_id=self.worker_id)
        while True:
            await asyncio.sleep(_RENEW_INTERVAL_SECONDS)
            try:
                # 先确认这把锁还是自己的，再续期。不确认的话，TTL 已经过期、
                # 别人拿走之后，这次续期会把别人的租约延长。
                if await self._redis.get(key) != self._instance_id:
                    raise LeaseLost(
                        f"机器号 {self.worker_id} 已被别的进程持有（本进程 {self._instance_id}）"
                    )
                await self._redis.expire(key, _LEASE_TTL_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.critical(
                    "雪花机器号续租失败，进程即将退出 worker_id=%d instance_id=%s",
                    self.worker_id,
                    self._instance_id,
                    exc_info=True,
                )
                os.kill(os.getpid(), signal.SIGTERM)
                return


# --- 进程级单例 -------------------------------------------------------------
# 和 infra.redis / core.operlog 一致：定时任务和 taskiq worker 拿不到请求，需要一条
# 不依赖请求上下文的入口。

_generator: SnowflakeGenerator | None = None
_lease: WorkerIdLease | None = None


def next_id() -> int:
    """发一个 id。装配没跑过就抛 —— 静默退化成自增或随机数会让主键语义悄悄变掉。"""
    if _generator is None:
        raise RuntimeError("雪花发号器未初始化，检查 lifespan 是否调了 start_snowflake")
    return _generator.next_id()


async def start_snowflake(redis: PrefixedRedis, *, instance_id: str) -> None:
    """在 lifespan 里租机器号并建发号器。重复调用直接返回。"""
    global _generator, _lease
    if _generator is not None:
        return
    lease = WorkerIdLease(redis, instance_id=instance_id)
    worker_id = await lease.acquire()
    _lease = lease
    _generator = SnowflakeGenerator(worker_id)


async def stop_snowflake() -> None:
    """归还机器号。必须排在关 redis 客户端之前。"""
    global _generator, _lease
    lease, _lease = _lease, None
    _generator = None
    if lease is not None:
        await lease.release()


def set_generator(generator: SnowflakeGenerator | None) -> None:
    """测试用：塞一个固定机器号的发号器，不碰 Redis。"""
    global _generator
    _generator = generator

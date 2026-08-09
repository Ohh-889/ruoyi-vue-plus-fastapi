"""落库层：队列 + 常驻消费协程。

采集端只管往队列里扔，写库在后台批量做，业务请求
不等它。区别是这里队列满了会显式丢弃并告警，行为比线程池的拒绝策略更好预期。
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any, Protocol, runtime_checkable

import structlog

from app.core.operlog.types import OperLogEvent

logger = structlog.get_logger(__name__)


@runtime_checkable
class LogSink(Protocol):
    """日志的最终去处。接了数据库之后加一个 DbSink 即可，上层一行都不用改。"""

    async def write(self, events: Sequence[OperLogEvent]) -> None: ...


def event_to_dict(event: OperLogEvent) -> dict[str, Any]:
    data = asdict(event)
    data["oper_time"] = event.oper_time.isoformat()
    return data


class StdoutSink:
    """结构化输出，接数据库之前的默认实现。"""

    def __init__(self, logger_name: str = "app.operlog") -> None:
        self._logger = structlog.get_logger(logger_name)

    async def write(self, events: Sequence[OperLogEvent]) -> None:
        for event in events:
            # 字段直接摊进日志，不再自己 json.dumps。LOG_JSON 打开时整行本来就是 JSON，
            # 再套一层会变成字符串里嵌 JSON，采集器要解两次才拿得到字段。
            self._logger.info("操作日志", **event_to_dict(event))


def _report_consumer_exit(task: asyncio.Task[None]) -> None:
    """消费协程只该被 aclose 取消，自己退出说明出了预料之外的错。

    下一次 emit 会把它重建起来，但不记这一条的话，中间积压和丢掉的事件没有任何痕迹。
    """
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.error("操作日志消费协程意外退出", exc_info=exc)


class OperLogRecorder:
    """把 OperLogEvent 收进队列，由后台协程批量交给 sink。"""

    def __init__(self, sink: LogSink, *, maxsize: int = 1000, batch_size: int = 50) -> None:
        self._sink = sink
        self._batch_size = batch_size
        self._queue: asyncio.Queue[OperLogEvent] = asyncio.Queue(maxsize)
        self._task: asyncio.Task[None] | None = None

    def emit(self, event: OperLogEvent) -> None:
        """同步、绝不阻塞请求。队列满了就丢日志，不能让日志拖垮业务。"""
        self._ensure_consumer()
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning(
                "操作日志队列已满，丢弃",
                method=event.request_method,
                path=event.oper_url,
            )

    def _ensure_consumer(self) -> None:
        """惰性起消费协程，顺带在它意外退出后重建。

        emit 一定是在请求处理中调用的，此刻必有运行中的事件循环；拿不到就说明是在同步上下文
        里误用了，直接放弃并告警，不去自建循环。
        """
        if self._task is not None and not self._task.done():
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            logger.warning("没有运行中的事件循环，操作日志消费协程未启动")
            return
        self._task = asyncio.create_task(self._consume(), name="oper-log-recorder")
        self._task.add_done_callback(_report_consumer_exit)

    async def aclose(self, drain_timeout: float = 5.0) -> None:
        """先等队列排空，别把已经采到的日志丢了；排不空就告警后放弃。"""
        if self._task is None:
            return
        try:
            await asyncio.wait_for(self._queue.join(), drain_timeout)
        except TimeoutError:
            logger.warning(
                "操作日志没能在超时内写完，剩下的丢弃",
                drain_timeout=drain_timeout,
                dropped=self._queue.qsize(),
            )
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._task = None

    async def _consume(self) -> None:
        while True:
            batch = [await self._queue.get()]
            while len(batch) < self._batch_size:
                try:
                    batch.append(self._queue.get_nowait())
                except asyncio.QueueEmpty:
                    break
            try:
                await self._sink.write(batch)
            except Exception:
                # sink 挂掉不能带走消费协程，否则后面所有日志都堵死在队列里
                logger.exception("操作日志写入失败，整批丢弃", dropped=len(batch))
            finally:
                for _ in batch:
                    self._queue.task_done()


# --- 全局单例 ---------------------------------------------------------------
# 与 infra.redis 一致：定时任务、CLI 拿不到 Request，需要一条不依赖请求上下文的入口。
# 惰性创建，让测试能在第一次使用前换掉它。

_recorder: OperLogRecorder | None = None


def get_recorder() -> OperLogRecorder:
    global _recorder
    if _recorder is None:
        _recorder = OperLogRecorder(StdoutSink())
    return _recorder


def set_recorder(recorder: OperLogRecorder | None) -> None:
    """测试用：替换单例。传 None 表示重置。"""
    global _recorder
    _recorder = recorder


async def close_recorder() -> None:
    global _recorder
    if _recorder is not None:
        await _recorder.aclose()
        _recorder = None

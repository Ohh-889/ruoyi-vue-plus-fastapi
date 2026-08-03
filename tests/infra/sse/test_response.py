from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from app.infra.sse import TextStreamOptions, text_event_stream


async def pieces(*values: str) -> AsyncIterator[str]:
    for value in values:
        yield value


async def collect(source: AsyncIterator[str], **overrides: float | int) -> list[str]:
    options = TextStreamOptions(**overrides)  # type: ignore[arg-type]
    return [frame async for frame in text_event_stream(source, options=options)]


def deltas(frames: list[str]) -> list[str]:
    return [
        json.loads(frame.removeprefix("event: delta\ndata: ").strip())["text"]
        for frame in frames
        if frame.startswith("event: delta\n")
    ]


async def test_every_piece_arrives_in_order_followed_by_done() -> None:
    frames = await collect(pieces("你", "好", "世界"))

    assert deltas(frames) == ["你", "好", "世界"]
    assert json.loads(frames[-1].removeprefix("event: done\ndata: ").strip()) == {"chunks": 3}


async def test_empty_pieces_are_skipped() -> None:
    """一条空 data 在 SSE 里没有意义，只是白占一次往返。"""
    frames = await collect(pieces("a", "", "b"))

    assert deltas(frames) == ["a", "b"]


async def test_a_failure_midway_is_reported_inside_the_stream() -> None:
    """流一开始 HTTP 状态码就已经是 200 了，改不成 500，错误只能在流里带回去。"""

    async def breaks() -> AsyncIterator[str]:
        yield "开头"
        raise RuntimeError("模型连接断了")

    frames = await collect(breaks())

    assert deltas(frames) == ["开头"]
    assert json.loads(frames[-1].removeprefix("event: error\ndata: ").strip()) == {
        "code": "500",
        "msg": "内容生成失败，请重试",
    }
    assert not any(frame.startswith("event: done") for frame in frames)


async def test_the_public_message_never_leaks_the_real_cause() -> None:
    async def breaks() -> AsyncIterator[str]:
        raise RuntimeError("redis://10.0.0.7:6379 连接被拒绝")
        yield ""  # pragma: no cover  只为让它成为异步生成器

    frames = await collect(breaks())

    assert "10.0.0.7" not in "".join(frames)


async def test_a_silent_producer_still_gets_pinged() -> None:
    """产出第一个字之前可能要等很久，这段时间不发字节的话反代会把连接掐掉。"""

    async def slow() -> AsyncIterator[str]:
        await asyncio.sleep(0.1)
        yield "终于"

    frames = await collect(slow(), ping_interval=0.02)

    assert ": ping\n\n" in frames
    assert deltas(frames) == ["终于"]


async def test_a_slow_consumer_makes_the_producer_wait_instead_of_dropping() -> None:
    """通知那边读得慢就踢掉，这里必须反过来：一个字都不能丢。"""
    produced: list[str] = []

    async def counted() -> AsyncIterator[str]:
        for index in range(10):
            produced.append(str(index))
            yield str(index)

    stream = text_event_stream(counted(), options=TextStreamOptions(queue_size=2))
    first = await anext(stream)
    await asyncio.sleep(0.01)

    # 队列容量 2，消费方只取了 1 条，产出端必须被卡住而不是继续跑完
    assert len(produced) < 10

    rest = [frame async for frame in stream]

    assert deltas([first, *rest]) == [str(index) for index in range(10)]


async def test_the_producer_is_cancelled_when_the_client_walks_away() -> None:
    """客户端中途关页面，产出端得跟着停，否则它会一直算下去。"""
    cancelled = asyncio.Event()

    async def endless() -> AsyncIterator[str]:
        try:
            while True:
                yield "x"
                await asyncio.sleep(0.01)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    stream = text_event_stream(endless())
    await anext(stream)

    await stream.aclose()
    await asyncio.sleep(0.01)

    assert cancelled.is_set()

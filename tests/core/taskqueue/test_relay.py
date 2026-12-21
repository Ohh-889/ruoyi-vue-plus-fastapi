"""relay 的回收节奏。

领取每秒一次是设计如此（别的实例写的行只能靠轮询发现），回收不是：它找的是卡了十分钟的
行，跟着每秒跑等于白写库。这两条节奏一旦又缠回一起，日志和数据库都不会报错，只会悄悄多出
每天八万多次 UPDATE，所以拿测试钉住。
"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.taskqueue.relay import TaskRelay
from app.modules.notification.repository import DeliveryRepository, TaskRepository

INSTANCE = "test-instance"


class _FakeSession:
    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    async def commit(self) -> None:
        return None


def session_factory() -> _FakeSession:
    return _FakeSession()


@pytest.fixture
def reclaims(monkeypatch: pytest.MonkeyPatch) -> list[None]:
    """记下 reclaim_stuck 被调了几次，顺便让领取永远空手而归。"""
    calls: list[None] = []

    async def fake_reclaim(self: TaskRepository, **kwargs: Any) -> int:
        calls.append(None)
        return 0

    async def fake_claim(self: TaskRepository, **kwargs: Any) -> list[Any]:
        return []

    monkeypatch.setattr(TaskRepository, "reclaim_stuck", fake_reclaim)
    monkeypatch.setattr(TaskRepository, "claim_due", fake_claim)
    monkeypatch.setattr(DeliveryRepository, "claim_pending", fake_claim)
    return calls


def a_relay(*, reclaim_interval: float | None = None) -> TaskRelay:
    return TaskRelay(
        session_factory,  # type: ignore[arg-type]
        instance_id=INSTANCE,
        reclaim_interval=reclaim_interval,
    )


async def test_the_first_tick_reclaims(reclaims: list[None]) -> None:
    """进程刚起来时表里可能正躺着上个进程崩溃留下的 sent 行，不能等到下个周期。"""
    await a_relay()._tick()

    assert len(reclaims) == 1


async def test_the_next_tick_does_not_reclaim_again(reclaims: list[None]) -> None:
    """回归：这一条挂了就说明回收又跟着领取每秒跑了。"""
    relay = a_relay()

    await relay._tick()
    await relay._tick()
    await relay._tick()

    assert len(reclaims) == 1


async def test_reclaim_runs_again_once_its_interval_has_passed(reclaims: list[None]) -> None:
    """间隔为 0 就是"每轮都到点"，证明拦住后面几轮的是间隔本身，不是"只跑一次"。"""
    relay = a_relay(reclaim_interval=0)

    await relay._tick()
    await relay._tick()

    assert len(reclaims) == 2


def test_the_reclaim_interval_defaults_to_half_the_stuck_threshold() -> None:
    """一行卡住之后最多再等这么久就会被捞回来。"""
    from app.config import get_settings

    assert a_relay()._reclaim_interval == get_settings().notify_stuck_after_seconds / 2


async def test_claiming_still_runs_every_tick(
    reclaims: list[None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """领取的节奏不许被这次改动带偏，它每轮都得跑。"""
    claims: list[None] = []

    async def counting_claim(self: TaskRepository, **kwargs: Any) -> list[Any]:
        claims.append(None)
        return []

    monkeypatch.setattr(TaskRepository, "claim_due", counting_claim)
    relay = a_relay()

    await relay._tick()
    await relay._tick()

    assert len(claims) == 2

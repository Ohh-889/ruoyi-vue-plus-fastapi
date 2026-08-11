"""缓存监控接口：响应长什么样、谁进得来。整理逻辑本身在 test_service.py 里。"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.cache.api.deps import get_cache_monitor_service
from app.modules.cache.constants import CachePerm
from app.modules.cache.service import CacheOverview, CommandStat
from tests.conftest import grant


class FakeCacheMonitorService:
    def __init__(self) -> None:
        self.calls = 0

    async def overview(self) -> CacheOverview:
        self.calls += 1
        return CacheOverview(
            info={"redis_version": "7.2.4", "aof_enabled": "0", "db0": "keys=12,expires=2"},
            db_size=12,
            command_stats=[CommandStat(name="get", calls=8)],
        )


@pytest.fixture(autouse=True)
def _clean_overrides() -> Iterator[None]:
    yield

    app.dependency_overrides.clear()


@pytest.fixture
def cache() -> Iterator[FakeCacheMonitorService]:
    service = FakeCacheMonitorService()
    app.dependency_overrides[get_cache_monitor_service] = lambda: service
    grant()

    yield service


def test_the_overview_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, cache: FakeCacheMonitorService
) -> None:
    """前端按 dbSize / commandStats 取值，改一个字母缓存监控页就空了。"""
    response = client.get(f"{v1_prefix}/monitor/cache")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["code"] == "0000"
    assert body["data"]["dbSize"] == 12
    assert body["data"]["commandStats"] == [{"name": "get", "value": "8"}]
    assert body["data"]["info"]["redis_version"] == "7.2.4"


def test_the_call_count_is_a_string_for_the_pie_chart(
    client: TestClient, v1_prefix: str, cache: FakeCacheMonitorService
) -> None:
    """RuoYi 的 CacheListInfoVo 里这一列就是字符串，前端的类型声明跟着它。"""
    response = client.get(f"{v1_prefix}/monitor/cache")

    assert response.json()["data"]["commandStats"][0]["value"] == "8"


def test_an_anonymous_caller_is_turned_away(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}/monitor/cache")

    assert response.status_code == 401


def test_a_session_without_the_cache_code_is_turned_away(
    client: TestClient, v1_prefix: str
) -> None:
    """登录了不等于看得见：这条回的是整个 redis 实例的运行数据，跨租户可见。

    给的是别的模块的码，挂错码和漏挂都只有这个方向验得出来。
    """
    grant("system:post:list")

    response = client.get(f"{v1_prefix}/monitor/cache")

    assert response.status_code == 403
    assert CachePerm.LIST not in response.json()["msg"]

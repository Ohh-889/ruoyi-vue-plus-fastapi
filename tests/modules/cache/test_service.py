"""缓存监控用例：redis 回来的东西怎么整理成监控页要的三块数据。

替身回的是真实 INFO 文本过一遍 redis-py 的解析器，不是手写的 dict。要测的正是"redis-py 把
数字和嵌套行解析掉了"这件事，自己造 dict 等于把被测对象也一起造了。

fakeredis 不实现 INFO，所以这一层没法接它。
"""

from __future__ import annotations

from typing import Any

# redis-py 没有公开这个解析器。升级 redis-py 时它要是挪了地方，这里会在收集阶段就报
# ImportError——比让替身悄悄回一个和真实 redis 不一样的结构好。
from redis._parsers.helpers import parse_info

from app.modules.cache.service import CacheMonitorService

SERVER_INFO = """# Server
redis_version:7.2.4
redis_mode:standalone
tcp_port:6379

# Clients
connected_clients:3

# Memory
used_memory_human:1.02M

# Persistence
aof_enabled:0
rdb_last_bgsave_status:ok

# CPU
used_cpu_user_children:0.005895

# Keyspace
db0:keys=12,expires=2,avg_ttl=0
"""

COMMAND_STATS = """# Commandstats
cmdstat_get:calls=8,usec=51,usec_per_call=6.38,rejected_calls=0,failed_calls=0
cmdstat_hset:calls=3,usec=30,usec_per_call=10.00,rejected_calls=0,failed_calls=0
errorstat_ERR:count=2
not-a-pair
"""


class FakeRedis:
    """只回放 INFO 和 DBSIZE 两条命令。"""

    def __init__(self, server_info: str = SERVER_INFO, stats: str = COMMAND_STATS) -> None:
        self._server_info = server_info
        self._stats = stats
        self.sections: list[str | None] = []

    async def info(self, section: str | None = None) -> dict[str, Any]:
        self.sections.append(section)
        return parse_info(self._stats if section == "commandstats" else self._server_info)

    async def dbsize(self) -> int:
        return 12


def a_service(redis: FakeRedis | None = None) -> CacheMonitorService:
    return CacheMonitorService(redis or FakeRedis())  # type: ignore[arg-type]


async def test_info_values_come_back_as_strings() -> None:
    """前端拿 aof_enabled 跟 '0' 做全等比较，回一个数字 0 会显示成"AOF 已开启"。"""
    overview = await a_service().overview()

    assert overview.info["aof_enabled"] == "0"
    assert overview.info["tcp_port"] == "6379"
    assert overview.info["used_cpu_user_children"] == "0.005895"
    assert overview.info["redis_version"] == "7.2.4"


async def test_a_keyspace_line_keeps_the_shape_redis_sent() -> None:
    """redis-py 把 `keys=12,expires=2` 解析成了 dict，端出去之前要拼回那一行。"""
    overview = await a_service().overview()

    assert overview.info["db0"] == "keys=12,expires=2,avg_ttl=0"


async def test_command_stats_carry_the_call_count_without_the_cmdstat_prefix() -> None:
    overview = await a_service().overview()

    assert [(stat.name, stat.calls) for stat in overview.command_stats] == [("get", 8), ("hset", 3)]


async def test_rows_that_are_not_command_calls_are_dropped() -> None:
    """错误计数和解析不了的行同在这一节，混进去就是饼图上一个看不懂的扇区。"""
    overview = await a_service().overview()

    names = [stat.name for stat in overview.command_stats]

    assert "errorstat_ERR" not in names
    assert "__raw__" not in names


async def test_the_key_count_comes_from_dbsize() -> None:
    overview = await a_service().overview()

    assert overview.db_size == 12


async def test_the_command_stats_are_read_from_their_own_section() -> None:
    """不带节名的 INFO 里没有 commandstats，少传这个参数命令统计会永远是空的。"""
    redis = FakeRedis()

    await a_service(redis).overview()

    assert redis.sections == [None, "commandstats"]

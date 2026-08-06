"""缓存监控的用例入口。对应 RuoYi 的 `CacheController.getInfo()`。

读的是 redis 服务端自己的统计（`INFO` / `DBSIZE`），没有本模块的 key，所以没有 repository：
这里没有"持久化"这件事，为对称建一个只转发三条命令的文件不会让谁更好读。

没有把 redis-py 解析好的 info 直接端出去，两个原因写在 `_as_text` 上。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.infra.redis import PrefixedRedis

# INFO commandstats 每一行的 key 都长这样：cmdstat_get、cmdstat_hset。
_CMDSTAT_PREFIX = "cmdstat_"


@dataclass(frozen=True, slots=True)
class CommandStat:
    """一个 redis 命令被调用了多少次。"""

    name: str
    calls: int


@dataclass(frozen=True, slots=True)
class CacheOverview:
    """缓存监控页要的三块数据。"""

    # 原样是 INFO 的每一行，值一律是字符串，理由见 _as_text
    info: dict[str, str]
    db_size: int
    command_stats: list[CommandStat]


class CacheMonitorService:
    def __init__(self, redis: PrefixedRedis) -> None:
        self._redis = redis

    async def overview(self) -> CacheOverview:
        """取 redis 的运行信息、key 总数和命令调用次数。

        三次往返没有合并成 pipeline：这是运维页面手工点的接口，省下的两次 RTT 换不来什么，
        而分开写能让每一行读出来在问 redis 什么。
        """
        info = await self._redis.info()
        db_size = await self._redis.dbsize()
        stats = await self._redis.info("commandstats")
        return CacheOverview(
            info={key: _as_text(value) for key, value in info.items()},
            db_size=db_size,
            command_stats=_command_stats(stats),
        )


def _as_text(value: Any) -> str:
    """把 redis-py 解析过的值还原成 INFO 里的那一行文本。

    redis-py 会顺手把数字转成 int/float、把 `keys=1,expires=0` 这种转成嵌套 dict。前端拿到的
    必须是字符串：它写的是 `info.aof_enabled === '0'`，收到数字 0 会显示成"AOF 已开启"。
    嵌套 dict 拼回 `k=v,k=v` 也是同一个道理——那本来就是 redis 发过来的原文。
    """
    if isinstance(value, Mapping):
        return ",".join(f"{key}={_as_text(item)}" for key, item in value.items())
    return str(value)


def _command_stats(section: Mapping[str, Any]) -> list[CommandStat]:
    """从 INFO commandstats 里挑出每个命令的调用次数。

    只认 `cmdstat_` 开头、又解析成了 dict 的行。别的行（`errorstat_*` 的错误计数、redis-py
    收拢认不出格式的行用的 `__raw__`）不是命令调用次数，混进去就是饼图上一个看不懂的扇区。
    """
    stats: list[CommandStat] = []
    for key, value in section.items():
        if not key.startswith(_CMDSTAT_PREFIX) or not isinstance(value, Mapping):
            continue
        stats.append(
            CommandStat(name=key[len(_CMDSTAT_PREFIX) :], calls=int(value.get("calls", 0)))
        )
    return stats

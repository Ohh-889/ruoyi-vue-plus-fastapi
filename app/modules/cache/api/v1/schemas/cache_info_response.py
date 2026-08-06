"""缓存监控总览的对外表示。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.cache.service import CacheOverview


class CommandStatItem(BaseModel):
    """一个命令的调用次数，饼图的一个扇区。"""

    name: str
    # 次数给字符串：字段名和类型都沿用 RuoYi CacheListInfoVo，迁过来的前端不用改，
    # ECharts 的 value 认数字串
    value: str


class CacheInfoResponse(BaseModel):
    """缓存监控总览，对应 RuoYi 的 CacheListInfoVo。

    `info` 是 INFO 的原样结果，值一律是字符串：前端按 `info.redis_version`、
    `info.used_memory_human` 这样逐个取，我们不挑字段，redis 版本之间多出来的行也就不会丢。
    """

    model_config = ConfigDict(populate_by_name=True)

    info: dict[str, str]
    db_size: int = Field(alias="dbSize")
    command_stats: list[CommandStatItem] = Field(alias="commandStats")

    @classmethod
    def from_overview(cls, overview: CacheOverview) -> CacheInfoResponse:
        return cls(
            info=overview.info,
            db_size=overview.db_size,
            command_stats=[
                CommandStatItem(name=stat.name, value=str(stat.calls))
                for stat in overview.command_stats
            ],
        )

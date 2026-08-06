"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 CacheListInfoVo，迁过来的前端不用改。

这些类型不出这个包。用例收发的是 `service.py` 里的 `CacheOverview`，两边靠响应上的
`from_overview()` 接起来。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.cache.api.v1.schemas.cache_info_response import CacheInfoResponse, CommandStatItem

__all__ = [
    "CacheInfoResponse",
    "CommandStatItem",
]

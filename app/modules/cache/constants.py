"""缓存监控模块使用的固定取值。"""

from __future__ import annotations

from enum import StrEnum


class CachePerm(StrEnum):
    """缓存监控接口要求的权限标识。取值逐字对齐 RuoYi `CacheController` 上的注解。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。
    """

    LIST = "monitor:cache:list"

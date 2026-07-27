"""仓储之外的端口。

领域层需要"一个能发号的东西"，但不该知道号是 redis INCR 发的还是数据库序列发的。
把它声明成端口，实现放在 `infrastructure/`——换实现时领域层和应用层一行都不用改。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class SerialGenerator(Protocol):
    async def next(self) -> str:
        """产出一个新的订单号。实现方负责保证唯一。"""
        ...

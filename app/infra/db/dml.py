"""DML 执行结果的读取。

`AsyncSession.execute()` 一律返回 `Result`，而 rowcount 只在 `CursorResult` 上。上游是有意
这么收的：ORM 的 insert/update 有几种变体运行时给的不是 CursorResult，重载层面区分不了，
SQLAlchemy 2.0.44 把返回类型统一收回 Result，要求调用方在确知的地方自己 cast。这里 cast
一次，不在每个仓储里各写一遍。
"""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy import CursorResult
from sqlalchemy.engine import Result


def affected_rows(result: Result[Any]) -> int:
    """DML 影响的行数。

    只能用于不带 RETURNING 的 INSERT / UPDATE / DELETE。带 RETURNING 的执行结果是
    ChunkedIteratorResult，取 rowcount 会 AttributeError。
    """
    return cast("CursorResult[Any]", result).rowcount

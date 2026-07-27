"""哪些类型可以进 JSON 缓存，以及各自转成什么。

单独成文件，是因为它的改动理由是"又有一种类型要往缓存里塞"，与客户端本身无关。

必须是函数不是类：`json.dumps(default=...)` 的签名由标准库定死，只接受
`(value) -> Any` 的可调用对象。
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel


def json_default(value: Any) -> Any:
    """json.dumps 兜不住的类型在这里收敛。

    只收企业项目里真的会往缓存塞的那几种；遇到没覆盖的类型仍然抛 TypeError，
    不做 str(value) 兜底——那样存进去的是不可逆的字符串，取出来才发现已经晚了。
    """
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, Decimal):
        # 转 float 会丢精度，金额类字段必须用字符串
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, set | frozenset):
        return list(value)
    if isinstance(value, Enum):
        return value.value
    raise TypeError(f"{type(value).__name__} 无法序列化成 JSON，请先自行转换")

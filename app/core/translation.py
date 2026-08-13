"""响应字段翻译：库里存的是 id，给前端的是那个 id 对应的东西。

对应 RuoYi 的 `@Translation`。打在 API schema 的字段上，序列化那一刻按当前调用链上备好的
对照表把值换掉：

    avatar: Annotated[int | None, Translated(TransType.OSS_ID_TO_URL)] = None

**对照表要在 endpoint 返回之前备好。** 序列化发生在 endpoint 返回之后，而 pydantic 的序列化
函数不能 await，走到这一层已经没有机会自己去查库。取数因此是调用方的事，这里只负责换 ——
一页几十行一次查完，逐行翻译会是几十次往返。

**没备表直接抛 `UntranslatedFieldError`**，不静默回 null。漏备的表现会是所有人的头像凭空
消失而没有一处报错，前端只当这批人都没设过头像。

判定用的数据不在 core，取数的人也不在 core：core 不能 import 业务模块，谁标了翻译谁负责在
自己的接口层把表备上。和 `core/sensitive.py` 的分工：两边都在序列化那一刻改写输出，那边按
调用者的身份决定给不给，这边按对照表决定给什么。
"""

from __future__ import annotations

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import GetCoreSchemaHandler
from pydantic_core import core_schema


class TransType(StrEnum):
    """翻译的种类。取值只在进程内用来对上表，不出现在对外契约里。"""

    OSS_ID_TO_URL = "oss_id_to_url"


class UntranslatedFieldError(RuntimeError):
    """字段标了翻译，这次调用却没备对照表。

    编码错误，不是业务错误：能修它的是写那条路由的人，所以不进 `ERROR_MAPPINGS`，按 500
    兜底。报错很吵，但错在开发期。

    抛在序列化里，调用方接到的是 pydantic 包了一层的 `PydanticSerializationError`，原始类型
    和这句消息都在它的 message 里。
    """

    def __init__(self, trans: TransType) -> None:
        super().__init__(f"这次调用没备 {trans} 的对照表，翻译不了")
        self.trans = trans


_tables: ContextVar[Mapping[TransType, Mapping[int, str]] | None] = ContextVar(
    "translations", default=None
)


def provide_translations(trans: TransType, table: Mapping[int, str]) -> None:
    """把一批 id 的翻译结果备在当前调用链上。请求入口用。

    同一种翻译备两次是合并不是替换：一次响应里可能有两批 id 分头取（列表每行的头像，加上
    别处的附件），后备的顶掉先备的话，先那批字段会变成翻不出来。

    不用复位：每个请求跑在自己的 task 上，上下文跟着 task 一起销毁。脱离请求的场景用下面的
    `translations_scope`。
    """
    _tables.set(_merged(trans, table))


@contextmanager
def translations_scope(trans: TransType, table: Mapping[int, str]) -> Generator[None]:
    """在当前调用链上备一份对照表，离开时恢复成进来时的样子。

    自己开调用链的场景（导出任务、消息处理器）和测试用它。用 token 复位而不是设回 None，
    理由和 `core/sensitive.py` 的 `guard_scope` 一样。
    """
    token = _tables.set(_merged(trans, table))
    try:
        yield
    finally:
        _tables.reset(token)


def translate(trans: TransType, value: int) -> str | None:
    """查一个 id 翻成什么。没备表抛错；备了但表里没有这一条给 None。

    这两种情况必须分开：前者是路由漏了备表，后者是那个 id 指向的东西被删了（文件删了、
    引用它的那行还在），后者对调用方来说就是"没有"。
    """
    tables = _tables.get()
    if tables is None or trans not in tables:
        raise UntranslatedFieldError(trans)
    return tables[trans].get(value)


def _merged(trans: TransType, table: Mapping[int, str]) -> dict[TransType, Mapping[int, str]]:
    """把新表并进当前这份。原地改的话会改到别的调用链手上那一份。"""
    current = _tables.get() or {}
    return {**current, trans: {**current.get(trans, {}), **table}}


@dataclass(frozen=True, slots=True)
class Translated:
    """字段翻译声明。放进 `Annotated[int | None, ...]` 里。

    只能标在 int 或 int | None 上，标错类型在 import 期就抛：翻译的入参是主键。输出是
    str | None，翻不出来的给 null。

    只挂序列化，入站校验一行不改 —— 收进来的仍然是那个 id，翻译结果不会被写回库里。
    """

    trans: TransType

    def apply(self, value: int | None) -> str | None:
        if value is None:
            return None
        return translate(self.trans, value)

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        schema = handler(source)
        inner = schema["schema"] if schema["type"] == "nullable" else schema
        if inner["type"] != "int":
            raise TypeError(f"Translated 只能标在 int 字段上，这里是 {source!r}")
        return {
            **schema,
            "serialization": core_schema.plain_serializer_function_ser_schema(
                self.apply,
                return_schema=core_schema.nullable_schema(core_schema.str_schema()),
            ),
        }

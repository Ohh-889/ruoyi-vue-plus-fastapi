"""响应字段脱敏：谁看得见明文由权限决定。

打在 API schema 的字段上，序列化那一刻按当前调用链的身份决定输出明文还是掩码：

    phonenumber: Annotated[str, Sensitive(Strategy.PHONE, perms=["system:user:edit"])]

和 `core/redact.py` 分工：那边按 key 名判断，管的是日志和操作日志落库的请求体，与调用者
是谁无关；这边按字段声明判断，管的是给调用者看的响应体，同一个字段对不同的人输出不同。
两边都不覆盖对方的场景，所以没有合并的余地。

判定实现不在这里。权限标识的通配规则在 `modules/permission/matcher.py`，core 不能 import
业务模块，复制一份匹配逻辑就会有两处真相，`system:*` 这类授权迟早两边判得不一样。所以这里
只留一个 ContextVar 装判定函数，由 `modules/auth/dependencies.py` 解析令牌时塞进来。

**拿不到判定函数时一律脱敏。** 匿名接口、定时任务、脚本都走这条路。反过来默认放行的话，
漏设上下文的表现是明文照常返回，没有任何地方报错。
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import GetCoreSchemaHandler
from pydantic_core import core_schema

MASK_CHAR = "*"


def mask(value: str, prefix: int, suffix: int, *, fixed: int | None = None) -> str:
    """保留前 prefix 位和后 suffix 位，中间换成掩码。

    留不够两头就整串打码，不是原样返回：`13` 这种长度不足的手机号按"前3后4"截出来两头会
    重叠，拼回去反而比原值还长，而且把仅有的两位都露了出去。

    fixed 给定时中间固定输出这么多个掩码字符，不跟着原值长度走。密文、令牌这类不希望从掩码
    长度反推出原值长度的用它。
    """
    if prefix < 0 or suffix < 0:
        raise ValueError("保留位数不能是负数")
    if len(value) <= prefix + suffix:
        return MASK_CHAR * len(value)
    middle = fixed if fixed is not None else len(value) - prefix - suffix
    return value[:prefix] + MASK_CHAR * middle + value[len(value) - suffix :]


def _phone(value: str) -> str:
    return mask(value, 3, 4)


def _id_card(value: str) -> str:
    return mask(value, 3, 4)


def _bank_card(value: str) -> str:
    return mask(value, 4, 4)


def _email(value: str) -> str:
    """保留首字符和整个域名：`z***@example.com`。

    域名不打码，它标识的是服务商不是人，盖掉之后客服拿着工单也认不出这是哪家的邮箱。

    掩码固定三个，不跟着本地部分的长度走，也不套用 `mask` 那条"两头留不够就整串盖掉"：
    首字符是这个策略的定义，`a@b.com` 连它一起盖掉的话前端连头像字母都取不出来。长度本来
    就靠固定掩码藏住了。
    """
    at = value.find("@")
    if at <= 0:
        return mask(value, 1, 0)
    return value[0] + MASK_CHAR * 3 + value[at:]


def _chinese_name(value: str) -> str:
    """只留姓：`张**`。"""
    return mask(value, 1, 0)


def _address(value: str) -> str:
    """盖掉末尾八个字。

    门牌号在尾部，前面的省市区留着才能看出这条记录大概在哪，而那部分不足以定位到人。
    """
    if len(value) <= 8:
        return MASK_CHAR * len(value)
    return value[: len(value) - 8] + MASK_CHAR * 8


def _ipv4(value: str) -> str:
    """只留第一段：`192.*.*.*`。"""
    head, _, rest = value.partition(".")
    if not rest:
        return value
    return f"{head}.{MASK_CHAR}.{MASK_CHAR}.{MASK_CHAR}"


class Strategy(StrEnum):
    """怎么盖。取值本身不对外，字段上写的是枚举成员。"""

    PHONE = "phone"
    ID_CARD = "id_card"
    BANK_CARD = "bank_card"
    EMAIL = "email"
    CHINESE_NAME = "chinese_name"
    ADDRESS = "address"
    IPV4 = "ipv4"


_STRATEGIES: dict[Strategy, Callable[[str], str]] = {
    Strategy.PHONE: _phone,
    Strategy.ID_CARD: _id_card,
    Strategy.BANK_CARD: _bank_card,
    Strategy.EMAIL: _email,
    Strategy.CHINESE_NAME: _chinese_name,
    Strategy.ADDRESS: _address,
    Strategy.IPV4: _ipv4,
}


# 判定端口：给定这个字段声明的权限，回答当前调用链能不能看明文。由 auth 在解析令牌时绑定。
type SensitiveGuard = Callable[[tuple[str, ...]], bool]

_guard: ContextVar[SensitiveGuard | None] = ContextVar("sensitive_guard", default=None)


def set_guard(guard: SensitiveGuard | None) -> None:
    """请求入口用。

    不用复位：每个请求跑在自己的 task 上，上下文跟着 task 一起销毁。脱离请求的场景用
    下面的 guard_scope。
    """
    _guard.set(guard)


@contextmanager
def guard_scope(guard: SensitiveGuard) -> Generator[None]:
    """在当前调用链上换一个判定函数，离开时恢复成进来时的那个。

    导出任务、消息处理器这些自己开调用链的场景用它。用 token 复位而不是设回 None，理由和
    `core/tenant.py` 的 tenant_scope 一样。
    """
    token = _guard.set(guard)
    try:
        yield
    finally:
        _guard.reset(token)


def can_see(perms: tuple[str, ...]) -> bool:
    """当前调用链看不看得到声明了这组权限的字段。"""
    guard = _guard.get()
    if guard is None:
        return False
    return guard(perms)


@dataclass(frozen=True, slots=True, init=False)
class Sensitive:
    """字段脱敏声明。放进 `Annotated[str, ...]` 里。

    perms 是豁免条件，持有其中任意一条就看明文。**留空表示只有超管能看**，不是不限：
    `permission/matcher.py` 的 `satisfies` 对空要求返回放行，那条语义用在接口鉴权上是对的
    （没声明就是不限），照搬到这里方向正好反了，所以空 perms 在判定函数里单独处理。

    只能标在 str 或 str | None 上，标错类型在 import 期就抛。数字字段真要脱敏得先想清楚
    输出的还是不是数字，让它静默失效比报错更难查。
    """

    strategy: Strategy
    perms: tuple[str, ...] = ()

    def __init__(self, strategy: Strategy, *, perms: Sequence[str] = ()) -> None:
        # 收一个裸字符串会被 tuple() 拆成一个个字符，判定时每个字符都当成一条权限标识，
        # 结果是谁都豁免不了，而且只在那个字段上悄悄发生。
        if isinstance(perms, str):
            raise TypeError("perms 要给一组权限标识，不是单个字符串")
        object.__setattr__(self, "strategy", strategy)
        object.__setattr__(self, "perms", tuple(perms))

    def apply(self, value: str | None) -> str | None:
        """按当前调用链的身份决定输出。给 Excel 导出那条路直接调，它不走序列化。"""
        if value is None or value == "":
            return value
        if can_see(self.perms):
            return value
        return _STRATEGIES[self.strategy](value)

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        schema = handler(source)
        inner = schema["schema"] if schema["type"] == "nullable" else schema
        if inner["type"] != "str":
            raise TypeError(f"Sensitive 只能标在 str 字段上，这里是 {source!r}")
        return {
            **schema,
            "serialization": core_schema.plain_serializer_function_ser_schema(
                self.apply,
                return_schema=core_schema.nullable_schema(core_schema.str_schema()),
            ),
        }

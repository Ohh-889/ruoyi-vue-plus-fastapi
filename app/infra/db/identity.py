"""当前操作者：审计字段自动填充的数据来源。

`create_by` / `update_by` / `create_dept` 要知道这次写入是谁做的，而 repository 手上只有
会话，拿不到请求。和租户一样放 ContextVar，由请求入口设置。

没有操作者时这几列留空。定时任务、数据迁移这类写入本来就没有操作人，RuoYi 那样填一个 -1
会让审计记录里多出一个不存在的用户 id，查的人还得先知道 -1 是什么意思。
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Operator:
    """这次写入是谁做的。只有审计要用的两个 id，不是登录会话的副本。

    存 dept_id 而不是部门名：审计列记的是归属，部门改名之后旧数据仍然要指向同一个部门。
    """

    user_id: int
    dept_id: int | None = None


_current_operator: ContextVar[Operator | None] = ContextVar("current_operator", default=None)


def get_current_operator() -> Operator | None:
    """当前调用链上是谁在操作，没设过返回 None。"""
    return _current_operator.get()


def set_current_operator(operator: Operator | None) -> None:
    """请求入口用。

    不用复位：每个请求跑在自己的 task 上，上下文跟着 task 一起销毁，不会串到下一个请求。
    脱离请求的场景（定时任务、脚本）用 operator_scope，那里的调用链是自己开的，必须还原。
    """
    _current_operator.set(operator)


@contextmanager
def operator_scope(operator: Operator) -> Generator[None]:
    """在当前调用链上指定操作者，离开时恢复成进来时的值。

    用 token 复位，不是设回 None：嵌套时退出内层要回到外层那个操作者。
    """
    token = _current_operator.set(operator)
    try:
        yield
    finally:
        _current_operator.reset(token)

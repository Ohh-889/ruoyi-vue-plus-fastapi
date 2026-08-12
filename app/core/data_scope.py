"""当前调用链能看见哪些数据。

对应 RuoYi 的数据权限（`PlusDataPermissionHandler` + `DataScopeType`）。这里只有解析完的结果
和装它的 ContextVar，不碰 IO：拼 SQL 条件的是 `infra/db/data_scope.py`，而 infra 不许 import
业务模块，解析结果只能落在 core 才能被两边共用。这和 `core/tenant.py` 是同一个骨架。

RuoYi 的六种数据范围在解析那一步（`modules/permission/data_scope.py`）就塌成了下面这一个结构，
"谁是超管"、"`sys_role_dept` 里挂了哪些部门"这类业务判断不会漏到这里来：

    1 全部          → 上下文整个是 None，一条条件都不拼
    2 自定义        → dept_ids = sys_role_dept 里那些部门
    3 本部门        → dept_ids = (自己的部门,)
    4 本部门及以下  → dept_ids = 部门子树
    5 仅本人        → user_id = 自己
    6 部门及以下或本人 → dept_ids 和 user_id 都有

上下文是空的（None 或空元组）表示不过滤：超管、租户管理员、任一角色是"全部数据权限"，匿名请求，
以及一个角色都没挂的账号。最后那条是 RuoYi 的行为——`buildDataFilter` 遍历完空的角色集合之后
`conditions` 是空的，直接返回空串，等于放行。照抄了它，安全收口靠"账号必须挂角色"这条运营约束。
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RoleScope:
    """一个角色解析完的可见范围。两个字段之间是"或"，对应 RuoYi 第 6 种范围的模板。

    `dept_ids` 为空元组表示这个角色一个部门都够不着，对应 RuoYi 的 `elseSql`（` 1 = 0 `）和
    `getRoleCustom` 查不到时返回的 `"-1"`：两种写法拼出来的条件都恒假。为 None 表示这个角色
    不按部门限，只按人限（第 5 种范围）。
    """

    dept_ids: tuple[int, ...] | None = None
    user_id: int | None = None


_current_data_scope: ContextVar[tuple[RoleScope, ...] | None] = ContextVar(
    "current_data_scope", default=None
)


def get_current_data_scope() -> tuple[RoleScope, ...] | None:
    """当前调用链被限制在哪些范围里。给 `infra/db/data_scope.py` 读，业务侧不用调。"""
    return _current_data_scope.get()


def set_current_data_scope(scopes: tuple[RoleScope, ...] | None) -> None:
    """请求入口用（`modules/auth/dependencies.py` 解析令牌那一步）。

    不用复位：每个请求跑在自己的 task 上，上下文跟着 task 一起销毁。自己开调用链的场景用下面
    那个上下文管理器。
    """
    _current_data_scope.set(scopes)


@contextmanager
def data_scope(scopes: tuple[RoleScope, ...] | None) -> Generator[None]:
    """在当前调用链上指定可见范围，离开时恢复成进来时的值。

    **目前只有测试在用。** 和 `tenant_scope` / `operator_scope` 不一样：那两个是给 worker、
    开通租户这类脱离请求的调用链用的，而后台任务跑的是系统身份，数据权限上下文留空正好等于
    不过滤。留着它是因为不走 app 的模块级测试得自己设范围，而 `set_current_data_scope` 不
    复位，值会漏到同一个进程里的下一个用例。
    """
    token = _current_data_scope.set(scopes)
    try:
        yield
    finally:
        _current_data_scope.reset(token)

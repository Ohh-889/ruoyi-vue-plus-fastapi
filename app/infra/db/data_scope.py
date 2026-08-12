"""给查询拼上数据权限条件。

对应 RuoYi 的 `@DataPermission({@DataColumn(key, value)})`：那边标在 mapper 方法上，这里写在
repository 的语句上，一条查询标一次。可见范围本身在 `core/data_scope.py`。

**不做成自动过滤。** 租户条件能全表自动补，是因为它在任何查询上都成立；数据权限不成立 ——
RuoYi 自己也只标了一部分 mapper 方法，`selectUserById`、`selectDeptById` 都没标。全表补的话
登录第一步查用户就被这个人自己的数据权限拦住，登录途中查部门名也会查不到。软删除条件留在各模块
repository 里是同一个理由（见 `mixins.py` 的 `SoftDeleteMixin`）。代价是新写的查询会忘了标，
每个用得上它的模块因此有一份 `tests/modules/<模块>/test_data_scope.py` 钉着该过滤的那几条。

RuoYi 的 `joinStr` 在这里只剩"或"那一半：它给 update / delete 语句用"与"连接，因为
`SysUserMapper.updateById` 是一条直接发出去的 UPDATE。本项目的写入都是先把行读进会话再改字段，
越权由用例入口的 `ensure_visible` 挡，没有需要按数据权限过滤的批量 DML。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, Select, false, or_
from sqlalchemy.orm import QueryableAttribute

from app.core.data_scope import RoleScope, get_current_data_scope

# 归属列。收的是 `Model.dept_id` 这类 ORM 属性，它不继承 ColumnElement，靠 `__clause_element__`
# 在运行时交出真正的列，两种都要收（和 `sorting.py` 的 SortColumn 同一个理由）。
#
# 写成 `InstrumentedAttribute[int]` 会踩描述符协议：那个类定义了 `__get__`，标成它的 dataclass
# 字段一经实例访问就被类型检查器当成取值，`columns.dept` 的类型会塌成 `int`，`.in_()` 和 `==`
# 全都不认。
type IdColumn = ColumnElement[Any] | QueryableAttribute[Any]


@dataclass(frozen=True, slots=True)
class DataScopeColumns:
    """一张表按哪两列判归属，一组对应 RuoYi 一条 `@DataPermission` 里的那几个 `@DataColumn`。

    `dept` 是 `key = "deptName"` 那一条的替换值，`user` 是 `key = "userName"` 那一条。给 None
    表示这张表没有这一列——`sys_dept` 就只有部门列，落到"仅本人"那种范围上时整条查询恒假，
    和 RuoYi 模板匹配不上时走 `elseSql` 是一个结果。

    建成模块级常量放在 repository 顶部，别在每条语句里现拼：这两列是表的属性，不是查询的属性。
    """

    dept: IdColumn | None = None
    user: IdColumn | None = None


def apply_data_scope[T](statement: Select[tuple[T]], columns: DataScopeColumns) -> Select[tuple[T]]:
    """按当前调用链的可见范围给语句补条件，不受限时原样返回。

    角色之间取并集：一个人挂着"本部门"和"自定义"两个角色，两边的数据他都该看得见。
    """
    scopes = get_current_data_scope()
    if not scopes:
        return statement
    return statement.where(or_(*(_condition(scope, columns) for scope in scopes)))


def _condition(scope: RoleScope, columns: DataScopeColumns) -> ColumnElement[bool]:
    """一个角色的范围落到这张表上是什么条件。

    这个角色要限的列这张表没有时给恒假，对应 RuoYi 的 `elseSql`：模板里的占位符在注解里找不到
    替换值时，那个角色贡献的是 ` 1 = 0 `，而不是什么都不贡献。两者在"或"连接下结果一样，写成
    恒假是为了让"这个角色在这张表上什么都看不到"这件事在读代码时是显式的。
    """
    parts: list[ColumnElement[bool]] = []
    if scope.dept_ids is not None and columns.dept is not None:
        # 空集合渲染成恒假的 IN，和 RuoYi 的 getRoleCustom 查不到时返回 "-1" 是同一个效果。
        parts.append(columns.dept.in_(scope.dept_ids))
    if scope.user_id is not None and columns.user is not None:
        parts.append(columns.user == scope.user_id)
    if not parts:
        return false()
    return or_(*parts)

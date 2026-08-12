"""模块内不需要配置化的常量。"""

from __future__ import annotations

from enum import StrEnum


class DeptPerm(StrEnum):
    """本模块各接口要求的权限标识。取值逐字对齐 RuoYi `SysDeptController` 上的注解。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。

    端点引常量不写字面量。同一个码同时存在于这里、`sys_menu.perms` 和前端三处，写字面量
    意味着改一处另外两处静默失配，症状是按钮永远点不动而没有任何报错。
    """

    LIST = "system:dept:list"
    QUERY = "system:dept:query"
    ADD = "system:dept:add"
    EDIT = "system:dept:edit"
    REMOVE = "system:dept:remove"


# 根部门的父 id。RuoYi 用 0 不用 NULL，ancestors 也是从 "0" 开始拼的。
ROOT_DEPT_ID = 0

# 顶级部门的 ancestors 取值。
ROOT_DEPT_ANCESTORS = str(ROOT_DEPT_ID)

# ancestors 列里的分隔符。
ANCESTOR_SEPARATOR = ","

# 初始数据里的那个部门。删掉之后账号和岗位的归属全断了，所以不允许删。
DEFAULT_DEPT_ID = 100

DEPT_NAME_MAX_LENGTH = 30
DEPT_CATEGORY_MAX_LENGTH = 100
PHONE_MAX_LENGTH = 11
EMAIL_MAX_LENGTH = 50

# 只拦明显不是邮箱的输入。真要确认地址能收信只能发一封，正则再严也做不到，写复杂了反而会把
# 合法地址挡在外面。本模块自己声明一份，不去 import 别的模块的常量。
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

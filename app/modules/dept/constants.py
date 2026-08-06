"""模块内不需要配置化的常量。"""

from __future__ import annotations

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

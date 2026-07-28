"""模块内不需要配置化的常量。"""

from __future__ import annotations

from enum import StrEnum

# 根部门的父 id。RuoYi 用 0 不用 NULL，ancestors 也是从 "0" 开始拼的。
ROOT_DEPT_ID = 0

# ancestors 列里的分隔符。
ANCESTOR_SEPARATOR = ","

DEPT_NAME_MAX_LENGTH = 30


class DeptStatus(StrEnum):
    """部门状态。取值沿用 RuoYi，前端字典和存量数据都是这么存的。"""

    NORMAL = "0"
    DISABLED = "1"

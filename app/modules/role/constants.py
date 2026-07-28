"""角色模型使用的固定取值。"""

from __future__ import annotations

from enum import StrEnum


class DataScope(StrEnum):
    """角色的数据权限范围。"""

    ALL = "1"
    CUSTOM = "2"
    DEPARTMENT = "3"
    DEPARTMENT_AND_BELOW = "4"
    SELF = "5"
    DEPARTMENT_AND_BELOW_OR_SELF = "6"

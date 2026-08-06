"""角色模型使用的固定取值。"""

from __future__ import annotations

from enum import StrEnum

# 超级管理员角色。这一行不允许改也不允许删，删掉之后没人再进得了后台。
SUPER_ADMIN_ROLE_ID = 1

# 系统内置的两个角色标识。业务角色不能占用它们：权限判定认的是这两个字符串，被顶掉之后一个
# 普通角色就拿到了管理员的全部能力。
SUPER_ADMIN_ROLE_KEY = "superadmin"
TENANT_ADMIN_ROLE_KEY = "admin"
BUILTIN_ROLE_KEYS = frozenset({SUPER_ADMIN_ROLE_KEY, TENANT_ADMIN_ROLE_KEY})

# 和建表时的列宽一致，改动要连迁移一起改。
ROLE_NAME_MAX_LENGTH = 30
ROLE_KEY_MAX_LENGTH = 100
REMARK_MAX_LENGTH = 500

# 下拉框和批量授权一次能带多少个 id。上限是防御性的：没有它，一个几万项的 IN 就能让数据库
# 卡住，而这种请求通常不是攻击，是前端把整张表的 id 都拼了上来。
MAX_OPTION_IDS = 100
MAX_AUTH_USER_IDS = 100
# 一次授权能勾多少个菜单/部门。菜单树几百个节点是常态，所以给得比上面松。
MAX_BINDING_IDS = 2000


class DataScope(StrEnum):
    """角色的数据权限范围。"""

    ALL = "1"
    CUSTOM = "2"
    DEPARTMENT = "3"
    DEPARTMENT_AND_BELOW = "4"
    SELF = "5"
    DEPARTMENT_AND_BELOW_OR_SELF = "6"

"""角色模型使用的固定取值。"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum


class RolePerm(StrEnum):
    """本模块各接口要求的权限标识。取值逐字对齐 RuoYi `SysRoleController` 上的注解。

    授权那几条（`authUser/*`）在 RuoYi 那边卡的是角色自己的 list / edit，不另开一组码。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。
    """

    LIST = "system:role:list"
    QUERY = "system:role:query"
    ADD = "system:role:add"
    EDIT = "system:role:edit"
    REMOVE = "system:role:remove"
    EXPORT = "system:role:export"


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

# 导出时一次取多少行。取大了这一页的实体和转换结果同时压在内存里，取小了往返次数上去。
EXPORT_PAGE_SIZE = 500


class DataScope(StrEnum):
    """角色的数据权限范围。"""

    ALL = "1"
    CUSTOM = "2"
    DEPARTMENT = "3"
    DEPARTMENT_AND_BELOW = "4"
    SELF = "5"
    DEPARTMENT_AND_BELOW_OR_SELF = "6"


# 导出时把数据范围翻成文案。文案抄的是 RuoYi SysRoleVo 上那串 readConverterExp，从两边导出的
# 文件对得上。
#
# 不像状态那样查字典表，是因为 RuoYi 也没给数据范围建字典类型：取值由这个枚举定死，加一项要
# 连过滤逻辑一起改，不是部署方配得出来的东西。
DATA_SCOPE_LABELS: Mapping[str, str] = {
    DataScope.ALL: "全部数据权限",
    DataScope.CUSTOM: "自定义数据权限",
    DataScope.DEPARTMENT: "本部门数据权限",
    DataScope.DEPARTMENT_AND_BELOW: "本部门及以下数据权限",
    DataScope.SELF: "仅本人数据权限",
    DataScope.DEPARTMENT_AND_BELOW_OR_SELF: "部门及以下或本人数据权限",
}

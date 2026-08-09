"""岗位模块使用的固定取值。"""

from __future__ import annotations

from enum import StrEnum


class PostPerm(StrEnum):
    """本模块各接口要求的权限标识。取值逐字对齐 RuoYi `SysPostController` 上的注解。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。

    端点引常量不写字面量。同一个码同时存在于这里、`sys_menu.perms` 和前端三处，写字面量
    意味着改一处另外两处静默失配，症状是按钮永远点不动而没有任何报错。
    """

    LIST = "system:post:list"
    QUERY = "system:post:query"
    ADD = "system:post:add"
    EDIT = "system:post:edit"
    REMOVE = "system:post:remove"
    EXPORT = "system:post:export"


# 长度上限和建表时的列宽一致，改一个要两处一起改。
POST_CODE_MAX_LENGTH = 64
POST_NAME_MAX_LENGTH = 50
POST_CATEGORY_MAX_LENGTH = 100
REMARK_MAX_LENGTH = 500

# 下拉框一次最多按多少个岗位 id 查。上限是防御性的：这个参数由前端拼，拼错了会变成一条
# 几千个 id 的 IN。
MAX_OPTION_IDS = 100

# 导出时一次取多少行。取大了这一页的实体和转换结果同时压在内存里，取小了往返次数上去。
EXPORT_PAGE_SIZE = 500

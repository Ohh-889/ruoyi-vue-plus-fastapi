"""模块内不需要配置化的常量。

能在部署时调的都在 app/config.py。
"""

from __future__ import annotations

from enum import StrEnum

# 账号名列宽。归档改名要按这个长度截断，写死两处迟早会分叉。
USERNAME_MAX_LENGTH = 64

# 全局超级管理员的用户 id，和 RuoYi 一致。初始化脚本要显式建出这个 id 的账号，
# 不能靠自增分配。
SUPER_ADMIN_ID = 1


class UserStatus(StrEnum):
    """账号状态。取值沿用 RuoYi，前端字典和存量数据都是这么存的。"""

    NORMAL = "0"
    DISABLED = "1"


class Sex(StrEnum):
    """用户性别。"""

    MALE = "0"
    FEMALE = "1"
    UNKNOWN = "2"


# 用户类型。RuoYi 用它区分系统用户和 app 用户，现在只有一种，所以是常量不是枚举。
USER_TYPE_SYSTEM = "sys_user"

# 软删除归档账号名用的分隔符。注册时必须禁掉这个字符，否则有人注册 "alice#42" 就能和被
# 删掉的 42 号 alice 撞上。
ARCHIVED_NAME_SEPARATOR = "#"

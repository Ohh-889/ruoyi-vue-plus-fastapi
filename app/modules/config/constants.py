"""参数配置模块使用的固定取值和长度上限。"""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum


class ConfigPerm(StrEnum):
    """本模块各接口要求的权限标识。取值逐字对齐 RuoYi `SysConfigController` 上的注解。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。

    端点引常量不写字面量。同一个码同时存在于这里、`sys_menu.perms` 和前端三处，写字面量
    意味着改一处另外两处静默失配，症状是按钮永远点不动而没有任何报错。
    """

    LIST = "system:config:list"
    QUERY = "system:config:query"
    ADD = "system:config:add"
    EDIT = "system:config:edit"
    REMOVE = "system:config:remove"
    EXPORT = "system:config:export"


class ConfigType(StrEnum):
    """系统内置标记。取值和字典 sys_yes_no 一致，导出时靠它翻译成"是 / 否"。

    内置参数是随初始化数据一起装进来的，代码会按键名读它们，所以删不掉；键值照常允许改。
    """

    BUILTIN = "Y"
    CUSTOM = "N"


# 代码按键名读的两条内置参数，键名照搬 RuoYi。集中在这里而不是让各调用方各写一遍字面量：
# 键名写错的表现是 `value_of` 回空串、调用方静默按兜底值跑，没有任何一处会报错。
# 是否开启自助注册，`"true"` 才算开。兜底是 `REGISTER_ENABLED`
REGISTER_USER_KEY = "sys.account.registerUser"
# 管理端导入用户时给新账号设的初始密码。兜底是 `USER_IMPORT_DEFAULT_PASSWORD`
INIT_PASSWORD_KEY = "sys.user.initPassword"

# 布尔开关认的真值，取值范围沿用 RuoYi 那几条参数备注里写的 `true开启，false关闭`。
# 只认这一个词，`1` / `yes` 一律算关：备注里写的是什么，管理页上填的就该是什么。
FLAG_TRUE = "true"

# 新增和修改时允许的键名格式：字母开头，往后是字母、数字、点、下划线和连字符。
# 键名会拼进 redis 的缓存 key，放开 `*` 和 `?` 会让按模式清缓存那条路径误伤别的 key。
# 只卡写入，按键名查询那条不卡：接管一个已经装了怪键名的库时，那些参数仍然读得出来。
CONFIG_KEY_PATTERN = r"^[A-Za-z][A-Za-z0-9._-]*$"

# 参数在 redis 里的命名空间，真实 key 还会带上客户端的全局前缀。
# 不用 global 开头：参数是登录之后才读的业务数据，各租户可以配不同的值，必须隔离。
CACHE_NAMESPACE = "config"

# 缓存的兜底过期时间。写入路径每次都会主动失效，这个 TTL 只在失效漏掉时兜底（比如进程在
# 提交之后、失效之前被杀）。给得短会让参数白查库，给得长会让一次漏掉的失效拖很久。
CACHE_TTL = timedelta(hours=12)

# 导出时一次从库里取多少行。整张表不同时进内存，代价是页数多一点。
EXPORT_PAGE_SIZE = 500

# 长度上限和建表时的列宽一致，改一个要两处一起改。
CONFIG_NAME_MAX_LENGTH = 100
CONFIG_KEY_MAX_LENGTH = 100
CONFIG_VALUE_MAX_LENGTH = 500
REMARK_MAX_LENGTH = 500

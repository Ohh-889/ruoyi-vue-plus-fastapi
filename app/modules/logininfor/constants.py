"""模块内不需要配置化的常量。"""

from __future__ import annotations

from enum import StrEnum


class LoginInfoPerm(StrEnum):
    """本模块各接口要求的权限标识。取值逐字对齐 RuoYi `SysLogininforController` 上的注解。

    `UNLOCK` 卡的那条接口不在本模块：解锁删的是登录失败计数，计数器归 auth，接口跟着落在
    `/auth/lockout/{identity}`。码留在这里，它和 `sys_menu.perms` 里登录日志那一组是同一批。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。
    """

    LIST = "monitor:logininfor:list"
    REMOVE = "monitor:logininfor:remove"
    EXPORT = "monitor:logininfor:export"
    UNLOCK = "monitor:logininfor:unlock"


class LoginStatus(StrEnum):
    """这条记录是成功还是失败。取值和 models.py 里 status 列的注释一致。

    只有这两个值，登录 / 登出 / 注册三种事件靠 msg 分辨 —— 跟着 RuoYi 的表结构走。
    要按事件类型筛选得加一列，那是一次 schema 变更。
    """

    SUCCESS = "0"
    FAIL = "1"


# 各列的宽度，落库前按它截断。超长的值截断而不是报错：登录日志是旁路，不能因为某个字段
# 太长把登录本身弄失败。改这里要和 models.py 的 String(...) 一起改。
USERNAME_MAX_LENGTH = 50
CLIENT_KEY_MAX_LENGTH = 32
DEVICE_TYPE_MAX_LENGTH = 32
IP_MAX_LENGTH = 128
LOCATION_MAX_LENGTH = 255
BROWSER_MAX_LENGTH = 50
OS_MAX_LENGTH = 50
MESSAGE_MAX_LENGTH = 255

# 导出时一次取多少行。取大了这一页的实体和转换结果同时压在内存里，取小了往返次数上去。
EXPORT_PAGE_SIZE = 500

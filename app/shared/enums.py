"""跨模块共享的枚举。

进这里的门槛：已经有 3 个以上模块在用，而且本身不属于任何一个业务上下文。只有两三个模块用
的东西留在模块自己的 constants.py 里，共享它等于把那几个上下文焊死。

这里不放 ORM 列，只放取值。哪张表有 status 列、注释写什么，各模块自己声明。
"""

from __future__ import annotations

from enum import StrEnum


class Status(StrEnum):
    """启用 / 停用。取值和字典 sys_normal_disable 一致，改动要连字典数据一起改。

    只管"能不能用"这一件事。RuoYi 有 12 张表带 status 列，其中 4 张的取值范围一样但含义不
    同：操作日志是正常/异常、登录日志是成功/失败、公告是正常/关闭。那几张表各自定义自己的
    枚举，别套这个。
    """

    NORMAL = "0"
    DISABLED = "1"

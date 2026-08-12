"""模块内不需要配置化的常量。

采集端的枚举是字符串（`BusinessType.INSERT`、`OperStatus.FAIL`），落库的两列是整数，
取值跟着 RuoYi 的枚举序号走 —— 存量数据和现成的报表 SQL 都按数字筛。翻译表放在这里，
采集端不需要知道数据库存的是几。
"""

from __future__ import annotations

from enum import StrEnum

from app.core.operlog import BusinessType, OperatorType, OperStatus


class OperLogPerm(StrEnum):
    """本模块各接口要求的权限标识。取值逐字对齐 RuoYi `SysOperlogController` 上的注解。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。
    """

    LIST = "monitor:operlog:list"
    REMOVE = "monitor:operlog:remove"
    EXPORT = "monitor:operlog:export"


# 对齐 RuoYi BusinessType 的 ordinal。少一项就会落成 0（其它），所以加枚举成员时这里要跟着加，
# tests/modules/operlog/test_sink.py 会盯着两边一样全。
BUSINESS_TYPE_CODES: dict[BusinessType, int] = {
    BusinessType.OTHER: 0,
    BusinessType.INSERT: 1,
    BusinessType.UPDATE: 2,
    BusinessType.DELETE: 3,
    BusinessType.GRANT: 4,
    BusinessType.EXPORT: 5,
    BusinessType.IMPORT: 6,
    BusinessType.FORCE: 7,
    # 8 是 RuoYi 的 GENCODE（生成代码），本项目没有代码生成器，不产这个码。CLEAN 仍然排在 9：
    # 前端拿 sys_oper_type 字典翻译这一列，写成 8 的话清空操作在列表里显示成"生成代码"。
    BusinessType.CLEAN: 9,
}

# 对齐 RuoYi OperatorType 的 ordinal
OPERATOR_TYPE_CODES: dict[OperatorType, int] = {
    OperatorType.OTHER: 0,
    OperatorType.MANAGE: 1,
    OperatorType.MOBILE: 2,
}

# sys_oper_log.status：0 正常 1 异常
STATUS_CODES: dict[OperStatus, int] = {
    OperStatus.SUCCESS: 0,
    OperStatus.FAIL: 1,
}

# 各列的宽度，落库前按它截断。日志是旁路，一个超长的值不该让写入整批失败。
TITLE_MAX_LENGTH = 50
METHOD_MAX_LENGTH = 100
REQUEST_METHOD_MAX_LENGTH = 10
OPER_NAME_MAX_LENGTH = 50
DEPT_NAME_MAX_LENGTH = 50
OPER_URL_MAX_LENGTH = 255
OPER_IP_MAX_LENGTH = 128
OPER_LOCATION_MAX_LENGTH = 255
TEXT_MAX_LENGTH = 4000

# 导出时一次取多少行。这张表每行带着两列 4000 字符的文本，取得比别的模块小一点：一页的实体
# 和转换结果同时压在内存里，500 行就是 4MB 上下。
EXPORT_PAGE_SIZE = 200

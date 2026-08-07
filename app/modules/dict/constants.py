"""字典模块使用的固定取值和长度上限。"""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum


class YesNo(StrEnum):
    """字典数据的"是否默认"。取值和前端字典 sys_yes_no 一致，改动要两边一起改。

    一个类型下允许有多条 `Y`，和 RuoYi 一致：这一列只是给表单一个初始选项的提示，不是不变量。
    """

    YES = "Y"
    NO = "N"


# 字典类型的命名格式，和 RuoYi 的 RegexConstants.DICTIONARY_TYPE 一致：字母开头，往后只能是
# 小写字母、数字和下划线。前端拿它当对象的 key 用，放开大小写会出现只差一个字母的两个类型。
DICT_TYPE_PATTERN = r"^[a-z][a-z0-9_]*$"

# 字典数据在 redis 里的命名空间，真实 key 还会带上客户端的全局前缀。
# 不用 global 开头：字典是登录之后才读的业务数据，各租户的字典内容不一样，必须隔离。
CACHE_NAMESPACE = "dict"

# 缓存的兜底过期时间。写入路径每次都会主动失效，这个 TTL 只在失效漏掉时兜底（比如进程在
# 提交之后、失效之前被杀）。给得短会让字典白查库，给得长会让一次漏掉的失效拖很久。
CACHE_TTL = timedelta(hours=12)

# 导出时一次从库里取多少行。整张表不同时进内存，代价是页数多一点。
EXPORT_PAGE_SIZE = 500

# 长度上限和建表时的列宽一致，改一个要两处一起改。
DICT_NAME_MAX_LENGTH = 100
DICT_TYPE_MAX_LENGTH = 100
DICT_LABEL_MAX_LENGTH = 100
DICT_VALUE_MAX_LENGTH = 100
CSS_CLASS_MAX_LENGTH = 100
LIST_CLASS_MAX_LENGTH = 100
REMARK_MAX_LENGTH = 500

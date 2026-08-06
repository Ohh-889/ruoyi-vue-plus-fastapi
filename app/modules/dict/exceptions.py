"""字典模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。异常消息里带着冲突的类型名和键值，
那只进日志；对外文案是固定句子。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class DictError(Exception):
    """字典模块的业务异常基类。"""


class DictTypeNotFound(DictError):
    """字典类型不存在。

    按主键找不到、以及新增字典数据时填了一个没建过的 `dictType`，都是它。后者 RuoYi 不校验，
    结果是那条数据谁也查不到：前端按类型取字典时匹配不上，字典管理页按类型筛也筛不出来。
    """

    def __init__(self, identifier: int | str) -> None:
        super().__init__(f"字典类型不存在：{identifier}")
        self.identifier = identifier


class DictTypeDuplicated(DictError):
    """同一个租户下已经有同名的字典类型了。"""

    def __init__(self, dict_type: str) -> None:
        super().__init__(f"字典类型已存在：{dict_type}")
        self.dict_type = dict_type


class DictTypeInUse(DictError):
    """这个字典类型下还有字典数据，删不掉。"""

    def __init__(self, dict_type: str, dict_name: str) -> None:
        super().__init__(f"字典类型 {dict_name}（{dict_type}）下还有字典数据")
        self.dict_type = dict_type
        self.dict_name = dict_name


class DictDataNotFound(DictError):
    """字典数据 id 在库里没有对应的行。"""

    def __init__(self, dict_code: int) -> None:
        super().__init__(f"字典数据不存在：{dict_code}")
        self.dict_code = dict_code


class DictValueDuplicated(DictError):
    """同一个字典类型下已经有这个键值了。

    键值是前端拿来匹配标签的依据，重复之后同一个值会渲染出两种文案，取到哪一种看查询顺序。
    """

    def __init__(self, dict_type: str, dict_value: str) -> None:
        super().__init__(f"字典类型 {dict_type} 下已存在键值：{dict_value}")
        self.dict_type = dict_type
        self.dict_value = dict_value


# 由 app/main.py 在启动时登记进全局映射表。
#
# 除了"不存在"，其余都是 409：请求本身合法，是和库里已有的数据冲突，把那边的字典改个名、或者
# 先把类型下的数据删掉，同一个请求就能过。
DICT_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    DictTypeNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "字典类型不存在"),
    DictDataNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "字典数据不存在"),
    DictTypeDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "字典类型已存在"),
    DictTypeInUse: ErrorMapping(HTTPStatus.CONFLICT, "字典类型下存在字典数据，不允许删除"),
    DictValueDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "同一字典类型下已存在该键值"),
}

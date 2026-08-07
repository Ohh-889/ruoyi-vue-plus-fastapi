"""参数配置模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。异常消息里带着参数 id 和键名，
那只进日志；对外文案是固定句子。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class ConfigError(Exception):
    """参数配置模块的业务异常基类。"""


class ConfigNotFound(ConfigError):
    """参数 id 或键名在库里没有对应的行。"""

    def __init__(self, identifier: int | str) -> None:
        super().__init__(f"参数不存在：{identifier}")
        self.identifier = identifier


class ConfigKeyDuplicated(ConfigError):
    """同一个租户下已经有同名的参数键名了。"""

    def __init__(self, config_key: str) -> None:
        super().__init__(f"参数键名已存在：{config_key}")
        self.config_key = config_key


class BuiltinConfigNotDeletable(ConfigError):
    """内置参数删不掉。

    内置参数是代码按键名读的，删掉之后那段代码拿到的是"没配过"，而不是一个错。
    """

    def __init__(self, config_key: str) -> None:
        super().__init__(f"内置参数不能删除：{config_key}")
        self.config_key = config_key


# 由 app/main.py 在启动时登记进全局映射表。
#
# 两条 409：请求本身合法，是和库里已有的数据冲突。键名重复换个键名就能过；内置参数则是这一行
# 的状态不允许删，把它改成非内置之后同一个请求就能过。
CONFIG_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    ConfigNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "参数不存在"),
    ConfigKeyDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "参数键名已存在"),
    BuiltinConfigNotDeletable: ErrorMapping(HTTPStatus.CONFLICT, "内置参数不允许删除"),
}

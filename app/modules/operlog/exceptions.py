"""操作日志模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。异常消息里带着日志 id，那只进日志；
对外文案是固定句子。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class OperLogError(Exception):
    """操作日志模块的业务异常基类。"""


class OperLogNotFound(OperLogError):
    """日志 id 在库里没有对应的行。"""

    def __init__(self, oper_id: int) -> None:
        super().__init__(f"操作日志不存在：{oper_id}")
        self.oper_id = oper_id


# 由 app/main.py 在启动时登记进全局映射表。
OPER_LOG_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    OperLogNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "操作日志不存在"),
}

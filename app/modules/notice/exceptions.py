"""通知公告模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。异常消息里带着公告 id，那只进日志；
对外文案是固定句子。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class NoticeError(Exception):
    """通知公告模块的业务异常基类。"""


class NoticeNotFound(NoticeError):
    """公告 id 在库里没有对应的行。"""

    def __init__(self, notice_id: int) -> None:
        super().__init__(f"公告不存在：{notice_id}")
        self.notice_id = notice_id


# 由 app/main.py 在启动时登记进全局映射表。
NOTICE_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    NoticeNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "公告不存在"),
}

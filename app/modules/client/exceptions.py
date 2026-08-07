"""客户端模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class ClientError(Exception):
    """客户端模块的业务异常基类。"""


class ClientNotFound(ClientError):
    """请求带的 client_id 在库里没有对应的行。"""

    def __init__(self, client_id: str) -> None:
        super().__init__(f"客户端不存在：{client_id}")
        self.client_id = client_id


class GrantTypeNotAllowed(ClientError):
    """客户端在，但没开通这种登录方式。"""

    def __init__(self, client_id: str | None, grant_type: str) -> None:
        super().__init__(f"客户端 {client_id} 未开通授权类型：{grant_type}")
        self.client_id = client_id
        self.grant_type = grant_type


class ClientDisabled(ClientError):
    """客户端被停用，从这个端进来的人一个都登不了。"""

    def __init__(self, client_id: str | None) -> None:
        super().__init__(f"客户端已停用：{client_id}")
        self.client_id = client_id


class ClientRecordNotFound(ClientError):
    """管理接口要改的那一行不在库里。

    和 `ClientNotFound` 分开是因为对外表现不一样：那个在登录路上，只能含糊回一句 400，否则
    拿一堆 client_id 试一遍就能把注册表问出来；管理接口是超管在用，直说 404。
    """

    def __init__(self, key: int | str) -> None:
        super().__init__(f"客户端不存在：{key}")
        self.key = key


class ClientKeyDuplicated(ClientError):
    """客户端 key 已经被别的行占了。"""

    def __init__(self, client_key: str) -> None:
        super().__init__(f"客户端 key 已存在：{client_key}")
        self.client_key = client_key


# 由 app/main.py 在启动时登记进全局映射表。
CLIENT_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 前两个共用一句文案。分开写的话，拿一堆 client_id 挨个发一次登录，就能把这个部署开了
    # 哪些端、每个端开通了哪些登录方式全问出来。是哪一种只写进异常消息，进日志不进响应。
    ClientNotFound: ErrorMapping(HTTPStatus.BAD_REQUEST, "客户端认证类型异常"),
    GrantTypeNotAllowed: ErrorMapping(HTTPStatus.BAD_REQUEST, "客户端认证类型异常"),
    # 403 而不是 400：请求本身没毛病，是这个端被管理员停了，换参数重发也没用。
    ClientDisabled: ErrorMapping(HTTPStatus.FORBIDDEN, "客户端已停用，请联系管理员"),
    ClientRecordNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "客户端不存在"),
    ClientKeyDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "客户端key已存在"),
}

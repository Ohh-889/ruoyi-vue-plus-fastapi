"""操作日志的数据结构：声明用的 LogMeta 和采集出来的 OperLogEvent。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class BusinessType(StrEnum):
    """业务操作类型，对应"这个接口在干什么"。"""

    OTHER = "other"
    INSERT = "insert"
    UPDATE = "update"
    DELETE = "delete"
    GRANT = "grant"
    EXPORT = "export"
    IMPORT = "import"
    FORCE = "force"
    CLEAN = "clean"


class OperStatus(StrEnum):
    SUCCESS = "success"
    FAIL = "fail"


@dataclass(frozen=True, slots=True)
class LogMeta:
    """@oper_log 挂在 endpoint 上的声明。

    exclude_params 在装饰器里统一转成小写，匹配时不区分大小写。
    """

    title: str
    business_type: BusinessType = BusinessType.OTHER
    save_request: bool = True
    save_response: bool = True
    exclude_params: frozenset[str] = frozenset()


@dataclass(slots=True)
class OperLogEvent:
    """一次接口调用的完整记录，是采集层和落库层之间唯一的契约。"""

    title: str
    business_type: BusinessType
    status: OperStatus
    handler: str
    request_method: str
    oper_url: str
    oper_ip: str | None
    oper_name: str | None
    oper_param: str | None
    json_result: str | None
    error_msg: str | None
    status_code: int
    cost_ms: int
    oper_time: datetime

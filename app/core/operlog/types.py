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


class OperatorType(StrEnum):
    """操作人类别，对应"这次调用是从哪种端来的"。

    和 RuoYi 一样**由接口自己声明**，不去猜：想从 User-Agent 或者客户端 id 反推的话，
    同一个接口被 App 和后台都调时会记出两种值，而这一列的用途恰恰是筛"后台干的"。
    默认 MANAGE，因为绝大多数标了操作日志的接口都是后台管理接口。
    """

    OTHER = "other"
    MANAGE = "manage"
    MOBILE = "mobile"


@dataclass(frozen=True, slots=True)
class LogMeta:
    """@oper_log 挂在 endpoint 上的声明。

    exclude_params 在装饰器里统一转成小写，匹配时不区分大小写。
    """

    title: str
    business_type: BusinessType = BusinessType.OTHER
    operator_type: OperatorType = OperatorType.MANAGE
    save_request: bool = True
    save_response: bool = True
    exclude_params: frozenset[str] = frozenset()


@dataclass(slots=True)
class OperLogEvent:
    """一次接口调用的完整记录，是采集层和落库层之间唯一的契约。"""

    title: str
    business_type: BusinessType
    operator_type: OperatorType
    status: OperStatus
    # 落库要按租户隔离。采集端从 request.state 取，取不到就是默认租户——匿名接口
    # （登录、发码）本来就没有租户上下文。
    tenant_id: str | None
    handler: str
    request_method: str
    oper_url: str
    oper_ip: str | None
    oper_name: str | None
    dept_name: str | None
    oper_param: str | None
    json_result: str | None
    error_msg: str | None
    status_code: int
    cost_ms: int
    oper_time: datetime

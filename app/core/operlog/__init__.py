"""操作日志：声明 / 拦截 / 落库 三层解耦。

用法：接口上标 @oper_log，路由用 OperLogRoute 作为 route_class，其余自动完成。

    router = APIRouter(route_class=OperLogRoute)

    @router.post("/users")
    @oper_log("用户管理", business_type=BusinessType.INSERT)
    async def create_user(...): ...

只在增删改、导入导出、授权这类会改变状态的接口上标注。查询接口标了会让日志表几天就撑爆，
而且没有审计价值。
"""

from app.core.operlog.decorator import get_log_meta, oper_log
from app.core.operlog.recorder import (
    LogSink,
    OperLogRecorder,
    StdoutSink,
    close_recorder,
    get_recorder,
    set_recorder,
)
from app.core.operlog.route import OperLogRoute
from app.core.operlog.types import (
    BusinessType,
    LogMeta,
    OperatorType,
    OperLogEvent,
    OperStatus,
)

__all__ = [
    "BusinessType",
    "LogMeta",
    "LogSink",
    "OperLogEvent",
    "OperLogRecorder",
    "OperLogRoute",
    "OperStatus",
    "OperatorType",
    "StdoutSink",
    "close_recorder",
    "get_log_meta",
    "get_recorder",
    "oper_log",
    "set_recorder",
]

"""把采集到的操作日志写进 sys_oper_log。

实现 `app.core.operlog` 定义的 `LogSink` 端口。core 声明"日志最终要去哪"，这里回答"去这张
表"—— 采集层一行都不用改，也不知道有数据库这回事。

**放在业务模块里而不是 infra/**：这张表的 ORM 模型在隔壁 `models.py`，sink 只是把事件搬进
去，跟着模型走。放 infra 的话 infra 就要 import modules，依赖方向反了。

自己开会话，不复用请求级的那个：消费协程在后台跑，事件出队时那个请求早就结束了。
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.operlog import OperLogEvent
from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.infra.ipregion import get_ip_region
from app.modules.operlog.constants import (
    BUSINESS_TYPE_CODES,
    DEPT_NAME_MAX_LENGTH,
    METHOD_MAX_LENGTH,
    OPER_IP_MAX_LENGTH,
    OPER_LOCATION_MAX_LENGTH,
    OPER_NAME_MAX_LENGTH,
    OPER_URL_MAX_LENGTH,
    OPERATOR_TYPE_CODES,
    REQUEST_METHOD_MAX_LENGTH,
    STATUS_CODES,
    TEXT_MAX_LENGTH,
    TITLE_MAX_LENGTH,
)
from app.modules.operlog.models import OperLog


class DbSink:
    """一批事件一个事务。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def write(self, events: Sequence[OperLogEvent]) -> None:
        """整批插入。

        写失败不在这里兜：`OperLogRecorder` 会记 `logger.exception` 并丢掉这一批，日志挂了
        不能把消费协程带走，后面所有日志都会堵在队列里。
        """
        async with self._session_factory() as session:
            session.add_all([to_model(event) for event in events])
            await session.commit()


def to_model(event: OperLogEvent) -> OperLog:
    """事件 → 表行。两边的字段名和类型不一样，转换只在这一处。"""
    return OperLog(
        # 匿名接口（登录、发码）没有租户上下文，落到默认租户。留空的话这一列非空约束会炸，
        # 而一条日志不值得让整批写入失败。
        tenant_id=event.tenant_id or DEFAULT_TENANT_ID,
        title=_fit(event.title, TITLE_MAX_LENGTH),
        business_type=BUSINESS_TYPE_CODES[event.business_type],
        operator_type=OPERATOR_TYPE_CODES[event.operator_type],
        method=_fit(event.handler, METHOD_MAX_LENGTH),
        request_method=_fit(event.request_method, REQUEST_METHOD_MAX_LENGTH),
        oper_name=_fit(event.oper_name, OPER_NAME_MAX_LENGTH),
        dept_name=_fit(event.dept_name, DEPT_NAME_MAX_LENGTH),
        oper_url=_fit(event.oper_url, OPER_URL_MAX_LENGTH),
        oper_ip=_fit(event.oper_ip, OPER_IP_MAX_LENGTH),
        # 归属地在这一步才解析：采集端在 core，core 不能 import infra。放这里还有个好处，
        # 查库的开销落在后台消费协程上，不占请求。
        oper_location=_fit(get_ip_region().locate(event.oper_ip), OPER_LOCATION_MAX_LENGTH),
        oper_param=_fit(event.oper_param, TEXT_MAX_LENGTH),
        json_result=_fit(event.json_result, TEXT_MAX_LENGTH),
        status=STATUS_CODES[event.status],
        error_msg=_fit(event.error_msg, TEXT_MAX_LENGTH),
        oper_time=event.oper_time,
        cost_time=event.cost_ms,
    )


def _fit(value: str | None, limit: int) -> str:
    if not value:
        return ""
    return value[:limit]

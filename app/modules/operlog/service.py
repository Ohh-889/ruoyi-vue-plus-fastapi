"""操作日志的查询与清理用例。外部模块只调这里的方法，不碰 models.py 和 repository.py。

写入不在这里：日志由 `app/core/operlog` 采集，经 `sink.py` 落库。这个模块的用例只读和删。
一条日志不能被改，也不能手工补一条，否则审计记录就没有意义了。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow
from app.modules.operlog.constants import EXPORT_PAGE_SIZE
from app.modules.operlog.exceptions import OperLogNotFound
from app.modules.operlog.listing import OperLogCriteria
from app.modules.operlog.models import OperLog
from app.modules.operlog.repository import OperLogRepository

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class OperLogView:
    """一条操作日志的对外视图。

    `business_type` / `operator_type` / `status` 是表里存的数字，原样往外给：前端拿字典
    （sys_oper_type、sys_common_status）翻译成文案。
    """

    id: int
    tenant_id: str
    title: str
    business_type: int
    method: str
    request_method: str
    operator_type: int
    oper_name: str
    dept_name: str
    oper_url: str
    oper_ip: str
    oper_location: str
    oper_param: str
    json_result: str
    status: int
    error_msg: str
    oper_time: datetime | None
    cost_time: int


def _view(entry: OperLog) -> OperLogView:
    return OperLogView(
        id=entry.id,
        tenant_id=entry.tenant_id,
        title=entry.title,
        business_type=entry.business_type,
        method=entry.method,
        request_method=entry.request_method,
        operator_type=entry.operator_type,
        oper_name=entry.oper_name,
        dept_name=entry.dept_name,
        oper_url=entry.oper_url,
        oper_ip=entry.oper_ip,
        oper_location=entry.oper_location,
        oper_param=entry.oper_param,
        json_result=entry.json_result,
        status=entry.status,
        error_msg=entry.error_msg,
        oper_time=entry.oper_time,
        cost_time=entry.cost_time,
    )


class OperLogService:
    def __init__(self, session: AsyncSession, repository: OperLogRepository) -> None:
        self._session = session
        self._repository = repository

    async def list_oper_logs(
        self, criteria: OperLogCriteria, page: PageWindow
    ) -> PageResult[OperLogView]:
        """分页查日志。"""
        result = await self._repository.page(criteria, page)
        return PageResult(records=[_view(entry) for entry in result.records], total=result.total)

    async def iter_export_pages(
        self, criteria: OperLogCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[OperLogView]]:
        """按页交出导出数据，整张表不同时进内存。

        用 offset 翻页，所以导出期间新写进来的日志会把后面的行往后推，页边界上可能重复一行。
        这张表一直在追加，换成按 id 游标能避免，但那样就不支持按任意列排序了，而导出要跟着
        列表页的排序走。
        """
        current = 1
        while True:
            result = await self.list_oper_logs(criteria, PageWindow(current, size))
            if not result.records:
                return
            yield result.records
            if current * size >= result.total:
                return
            current += 1

    async def delete(self, oper_ids: Sequence[int]) -> None:
        """删一批日志。一次调用一个事务，有一条不存在就整批都不删。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的日志已经
        不在库里说明这一页的数据过期了（多半是别人刚清空过），静默成功会让操作者以为自己删掉
        了别的东西。
        """
        existing = await self._repository.existing_ids(oper_ids)
        missing = [oper_id for oper_id in oper_ids if oper_id not in existing]
        if missing:
            raise OperLogNotFound(missing[0])

        await self._repository.delete_by_ids(oper_ids)
        await self._session.commit()

    async def clean(self) -> None:
        """清空当前租户的日志。一次调用一个事务。

        删了多少条只进日志：这是一次不可逆的操作，出问题时要能对上"谁在什么时候清掉了多少"，
        而接口只回一句"清空成功"。清空这件事本身也会被记成一条新日志（`@oper_log`），所以清完
        表里立刻又有一条。RuoYi 也是这样。
        """
        removed = await self._repository.delete_all()
        await self._session.commit()
        logger.info("清空操作日志", removed=removed)

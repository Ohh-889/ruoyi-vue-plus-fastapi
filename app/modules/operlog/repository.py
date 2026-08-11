"""操作日志表的持久化。

`sys_oper_log` 没有软删除列，删了就是没了（和 RuoYi 一致）。租户条件是自动补的
（`infra/db/scoping.py`），下面因此看不到 tenant_id。清空那条不带 where 的 `delete` 也一样，
只会清掉当前租户自己的日志。

默认按主键倒序，和 RuoYi 的 `orderByDesc(SysOperLog::getOperId)` 一致：日志列表第一屏要的是
最近发生的事。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.infra.db.dml import affected_rows
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.operlog.listing import OperLogCriteria
from app.modules.operlog.models import OperLog

_SORT_COLUMNS = {
    "operId": OperLog.id,
    "title": OperLog.title,
    "businessType": OperLog.business_type,
    "operName": OperLog.oper_name,
    "operIp": OperLog.oper_ip,
    "status": OperLog.status,
    "operTime": OperLog.oper_time,
    "costTime": OperLog.cost_time,
}


def _filtered(criteria: OperLogCriteria) -> Select[tuple[OperLog]]:
    """把筛选条件拼成 where。

    标题、操作人、主机地址是模糊匹配，空串当成没填（和 RuoYi 的 `isNotBlank` 一致）；业务类型
    和状态是等值匹配。

    业务类型 0（其它）也照常当条件用。RuoYi 那边 `businessType > 0` 才拼，选"其它"筛出来的是
    全部日志。那是个 bug，不跟。
    """
    stmt = select(OperLog)
    if criteria.title:
        stmt = stmt.where(OperLog.title.contains(criteria.title, autoescape=True))
    if criteria.oper_name:
        stmt = stmt.where(OperLog.oper_name.contains(criteria.oper_name, autoescape=True))
    if criteria.oper_ip:
        stmt = stmt.where(OperLog.oper_ip.contains(criteria.oper_ip, autoescape=True))
    if criteria.business_type is not None:
        stmt = stmt.where(OperLog.business_type == criteria.business_type)
    if criteria.business_types:
        stmt = stmt.where(OperLog.business_type.in_(criteria.business_types))
    if criteria.status is not None:
        stmt = stmt.where(OperLog.status == criteria.status)
    # RuoYi 只有开始、结束时间同时存在时才拼 between。
    if criteria.oper_from is not None and criteria.oper_to is not None:
        stmt = stmt.where(OperLog.oper_time.between(criteria.oper_from, criteria.oper_to))
    return stmt


def _ordered(stmt: Select[tuple[OperLog]], sort: tuple[SortItem, ...]) -> Select[tuple[OperLog]]:
    """按前端要求排序，没要求就按主键倒序。同一秒里的几十条日志 oper_time 一样，兜底列必不可少。"""
    return apply_sort(
        stmt,
        sort,
        columns=_SORT_COLUMNS,
        tiebreak_field="operId",
        tiebreak_direction=SortDirection.DESC,
    )


class OperLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def page(self, criteria: OperLogCriteria, window: PageWindow) -> PageResult[OperLog]:
        """按条件分页查日志。"""
        return await paginate_scalars(
            self._session, _ordered(_filtered(criteria), criteria.sort), window
        )

    async def existing_ids(self, oper_ids: Collection[int]) -> set[int]:
        """这批 id 里哪些真的在库里。

        只取主键，不把整行拉回来：`oper_param` / `json_result` 两列各 4000 字符，删 100 条日志
        没必要为了校验存在性把它们读一遍。
        """
        if not oper_ids:
            return set()
        stmt = select(OperLog.id).where(OperLog.id.in_(oper_ids))
        return set((await self._session.scalars(stmt)).all())

    async def delete_by_ids(self, oper_ids: Collection[int]) -> None:
        """物理删除，不提交。"""
        if not oper_ids:
            return
        await self._session.execute(delete(OperLog).where(OperLog.id.in_(oper_ids)))

    async def delete_all(self) -> int:
        """清空当前租户的日志，不提交。返回删掉的条数。

        走 ORM 的 `delete()` 而不是 `TRUNCATE`：截断整张表会把别的租户的日志一起清掉，而且它
        隐式提交，包不进事务。
        """
        result = await self._session.execute(delete(OperLog))

        return affected_rows(result)

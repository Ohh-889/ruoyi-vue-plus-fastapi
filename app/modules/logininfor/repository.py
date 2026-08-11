"""登录日志的持久化。

`sys_logininfor` 没有软删除列，所以这里的语句一个隐含条件都没有，看到什么就是什么。租户条件
是自动补的（`infra/db/scoping.py`），下面因此看不到 tenant_id —— 删除和清空同样只作用于当前
租户。

默认按主键倒序，和 RuoYi 的 `orderByDesc(SysLogininfor::getInfoId)` 一致：日志表要看的是最近
发生了什么。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.infra.db.dml import affected_rows
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.logininfor.listing import LoginInfoCriteria
from app.modules.logininfor.models import LoginInfo

_SORT_COLUMNS = {
    "infoId": LoginInfo.id,
    "userName": LoginInfo.user_name,
    "ipaddr": LoginInfo.ipaddr,
    "status": LoginInfo.status,
    "loginTime": LoginInfo.login_time,
}


def _filtered(criteria: LoginInfoCriteria) -> Select[tuple[LoginInfo]]:
    """把筛选条件拼成 where。空串当成没填（和 RuoYi 的 `isNotBlank` 一致）。"""
    stmt = select(LoginInfo)
    if criteria.ipaddr:
        stmt = stmt.where(LoginInfo.ipaddr.contains(criteria.ipaddr, autoescape=True))
    if criteria.user_name:
        stmt = stmt.where(LoginInfo.user_name.contains(criteria.user_name, autoescape=True))
    if criteria.status is not None:
        stmt = stmt.where(LoginInfo.status == criteria.status)
    # RuoYi 只有开始、结束时间同时存在时才拼 between。
    if criteria.logged_from is not None and criteria.logged_to is not None:
        stmt = stmt.where(LoginInfo.login_time.between(criteria.logged_from, criteria.logged_to))
    return stmt


def _ordered(
    stmt: Select[tuple[LoginInfo]], sort: tuple[SortItem, ...]
) -> Select[tuple[LoginInfo]]:
    """按前端要求排序，没要求就按主键倒序。

    登录时间尤其容易撞：一批脚本请求的 login_time 常常落在同一秒，兜底列必不可少。
    """
    return apply_sort(
        stmt,
        sort,
        columns=_SORT_COLUMNS,
        tiebreak_field="infoId",
        tiebreak_direction=SortDirection.DESC,
    )


class LoginInfoRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entry: LoginInfo) -> None:
        """写进当前事务，不提交。事务边界归 service。

        不 flush：主键不用回填，写完这一条也没人再读它。
        """
        self._session.add(entry)

    async def page(self, criteria: LoginInfoCriteria, window: PageWindow) -> PageResult[LoginInfo]:
        """按条件分页查登录日志。"""
        stmt = _ordered(_filtered(criteria), criteria.sort)
        return await paginate_scalars(self._session, stmt, window)

    async def existing_ids(self, info_ids: Collection[int]) -> set[int]:
        """这批 id 里哪些真的在库里。只取主键，不把整行拉回来。"""
        if not info_ids:
            return set()
        stmt = select(LoginInfo.id).where(LoginInfo.id.in_(info_ids))
        return set((await self._session.scalars(stmt)).all())

    async def delete_by_ids(self, info_ids: Collection[int]) -> None:
        """物理删除，不提交。"""
        if not info_ids:
            return
        await self._session.execute(delete(LoginInfo).where(LoginInfo.id.in_(info_ids)))

    async def delete_all(self) -> int:
        """清空当前租户的登录日志，不提交。返回删掉的条数。

        走 ORM 的 `delete()` 而不是 `TRUNCATE`：截断整张表会把别的租户的日志一起清掉，而且它
        隐式提交，包不进事务。
        """
        result = await self._session.execute(delete(LoginInfo))
        return affected_rows(result)

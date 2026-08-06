"""公告表的持久化。

`sys_notice` 没有软删除列（和 RuoYi 一致），所以这里的语句一个隐含条件都没有，看到什么就是
什么。租户条件是自动补的（`infra/db/scoping.py`），下面因此看不到 tenant_id。

默认按主键升序，和 RuoYi 的 `orderByAsc(SysNotice::getNoticeId)` 一致。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.infra.db.pagination import paginate_scalars
from app.modules.notice.listing import NoticeCriteria
from app.modules.notice.models import Notice

_SORT_COLUMNS = {
    "noticeId": Notice.id,
    "noticeTitle": Notice.notice_title,
    "noticeType": Notice.notice_type,
    "status": Notice.status,
    "createTime": Notice.created_at,
}


def _filtered(criteria: NoticeCriteria, create_by: int | None) -> Select[tuple[Notice]]:
    """把筛选条件拼成 where。

    标题是模糊匹配，空串当成没填（和 RuoYi 的 `isNotBlank` 一致）；类型和状态是等值匹配。
    `create_by` 是用例把创建人账号名换出来的用户 id，None 表示没按创建人筛。
    """
    stmt = select(Notice)
    if criteria.notice_title:
        stmt = stmt.where(Notice.notice_title.contains(criteria.notice_title, autoescape=True))
    if criteria.notice_type is not None:
        stmt = stmt.where(Notice.notice_type == criteria.notice_type)
    if criteria.status is not None:
        stmt = stmt.where(Notice.status == criteria.status)
    if create_by is not None:
        stmt = stmt.where(Notice.create_by == create_by)
    # RuoYi 只有开始、结束时间同时存在时才拼 between。
    if criteria.created_from is not None and criteria.created_to is not None:
        stmt = stmt.where(Notice.created_at.between(criteria.created_from, criteria.created_to))
    return stmt


def _ordered(stmt: Select[tuple[Notice]], sort: tuple[SortItem, ...]) -> Select[tuple[Notice]]:
    """按前端要求排序，没要求就按主键。字段名不在白名单里的在接口层已经被拦下了。"""
    if not sort:
        return stmt.order_by(Notice.id)

    for item in sort:
        column = _SORT_COLUMNS[item.field]
        stmt = stmt.order_by(column.asc() if item.direction is SortDirection.ASC else column.desc())
    if all(item.field != "noticeId" for item in sort):
        # 排序列允许重复，再按主键兜一层，否则同一个排序值的几条翻页时会重复出现或者整条漏掉
        stmt = stmt.order_by(Notice.id)
    return stmt


class NoticeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, notice_id: int) -> Notice | None:
        """按主键取整行，找不到返回 None。别的租户的 id 同样取不到，条件补在这上面。"""
        return await self._session.get(Notice, notice_id)

    async def find_by_ids(self, notice_ids: Collection[int]) -> list[Notice]:
        """按一串 id 取整行。删除用例要靠它算出哪些 id 根本不存在。"""
        if not notice_ids:
            return []
        stmt = select(Notice).where(Notice.id.in_(notice_ids)).order_by(Notice.id)
        return list((await self._session.scalars(stmt)).all())

    async def page(
        self,
        criteria: NoticeCriteria,
        window: PageWindow,
        *,
        create_by: int | None = None,
    ) -> PageResult[Notice]:
        """按条件分页查公告。"""
        return await paginate_scalars(
            self._session, _ordered(_filtered(criteria, create_by), criteria.sort), window
        )

    async def add(self, notice: Notice) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(notice)
        await self._session.flush()

    async def delete_by_ids(self, notice_ids: Collection[int]) -> None:
        """物理删除，不提交。公告表没有软删除列，和 RuoYi 一致。"""
        if not notice_ids:
            return
        await self._session.execute(delete(Notice).where(Notice.id.in_(notice_ids)))

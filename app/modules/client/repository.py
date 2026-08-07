"""客户端表的持久化。

`sys_client` 不带租户隔离列：同一个端（PC、App）是所有租户共用的，查询条件只有软删除那一条。
它没有全局过滤器，每条语句都要自己带上，所以语句只收敛在这个文件里。

列表默认按主键升序，和 RuoYi 的 `orderByAsc(SysClient::getId)` 一致。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortItem
from app.infra.db.mixins import DelFlag
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.client.listing import ClientCriteria
from app.modules.client.models import Client

_SORT_COLUMNS = {
    "id": Client.id,
    "clientId": Client.client_id,
    "clientKey": Client.client_key,
    "status": Client.status,
}


def _filtered(criteria: ClientCriteria) -> Select[tuple[Client]]:
    """把筛选条件拼成 where。空串当成没填（和 RuoYi 的 `isNotBlank` 一致）。"""
    stmt = select(Client).where(Client.del_flag == DelFlag.EXISTS)
    if criteria.client_id:
        stmt = stmt.where(Client.client_id == criteria.client_id)
    if criteria.client_key:
        stmt = stmt.where(Client.client_key == criteria.client_key)
    if criteria.status is not None:
        stmt = stmt.where(Client.status == criteria.status)
    return stmt


def _ordered(stmt: Select[tuple[Client]], sort: tuple[SortItem, ...]) -> Select[tuple[Client]]:
    """按前端要求排序，没要求就按主键。"""
    return apply_sort(stmt, sort, columns=_SORT_COLUMNS, tiebreak_field="id")


class ClientRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_client_id(self, client_id: str) -> Client | None:
        """按客户端 id 查，找不到返回 None。

        查的是 client_id 列（调用方在登录请求里带的那一串），不是主键 id。
        """
        stmt = select(Client).where(
            Client.client_id == client_id,
            Client.del_flag == DelFlag.EXISTS,
        )
        return await self._session.scalar(stmt)

    async def find_by_id(self, record_id: int) -> Client | None:
        """按主键取整行，找不到或已软删除返回 None。"""
        stmt = select(Client).where(Client.id == record_id, Client.del_flag == DelFlag.EXISTS)
        return await self._session.scalar(stmt)

    async def find_by_ids(self, record_ids: Collection[int]) -> list[Client]:
        """按一串主键取整行。删除用例要靠它算出哪些 id 根本不存在。"""
        if not record_ids:
            return []
        stmt = (
            select(Client)
            .where(Client.id.in_(record_ids), Client.del_flag == DelFlag.EXISTS)
            .order_by(Client.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def page(self, criteria: ClientCriteria, window: PageWindow) -> PageResult[Client]:
        """按条件分页查客户端。"""
        return await paginate_scalars(
            self._session, _ordered(_filtered(criteria), criteria.sort), window
        )

    async def exists_key(self, *, client_key: str, exclude_id: int | None) -> bool:
        """客户端 key 有没有被占。改自己的时候要把自己排除掉。"""
        conditions = [Client.client_key == client_key, Client.del_flag == DelFlag.EXISTS]
        if exclude_id is not None:
            conditions.append(Client.id != exclude_id)
        return bool(await self._session.scalar(select(exists().where(*conditions))))

    async def add(self, client: Client) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(client)
        await self._session.flush()

"""客户端表的持久化。

`sys_client` 不带租户隔离列：同一个端（PC、App）是所有租户共用的，查询条件只有软删除
那一条。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.mixins import DelFlag
from app.modules.client.models import Client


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

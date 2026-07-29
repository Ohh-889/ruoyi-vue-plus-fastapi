"""登录日志的持久化。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.logininfor.models import LoginInfo


class LoginInfoRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entry: LoginInfo) -> None:
        """写进当前事务，不提交。事务边界归 service。

        不 flush：主键不用回填，写完这一条也没人再读它。
        """
        self._session.add(entry)

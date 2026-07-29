"""部门表的持久化。

租户隔离和软删除没有全局过滤器，每条查询都要自己带上，所以它们只收敛在这个文件里。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.mixins import DelFlag
from app.modules.dept.models import Dept


class DeptRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_name(self, dept_id: int) -> str | None:
        """只取部门名，找不到返回 None。

        取一列不取整行：调用方（登录时填会话）只要这个名字，整行会把一棵树的 ancestors
        也拉进来。
        """
        stmt = select(Dept.dept_name).where(
            Dept.id == dept_id,
            Dept.del_flag == DelFlag.EXISTS,
        )
        return await self._session.scalar(stmt)

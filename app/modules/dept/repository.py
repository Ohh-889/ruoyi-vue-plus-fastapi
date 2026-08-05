"""部门表的持久化。

软删除条件没有全局过滤器，每条查询都要自己带上，所以语句只收敛在这个文件里。租户条件是
自动补的（`infra/db/scoping.py`），但下面这条查询跑在登录途中，那时还没有租户上下文，补不
上——它按主键点查，拿到的是登录时刚认过的那个人自己的部门。
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.mixins import DelFlag
from app.modules.dept.models import Dept
from app.shared.enums import Status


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

    async def find_subtree_ids(self, dept_id: int) -> list[int]:
        """取本部门和所有子孙部门 id，部门不存在或已删除时返回空列表。"""
        root = await self._session.scalar(
            select(Dept).where(Dept.id == dept_id, Dept.del_flag == DelFlag.EXISTS)
        )
        if root is None:
            return []

        stmt = (
            select(Dept.id)
            .where(
                Dept.del_flag == DelFlag.EXISTS,
                or_(Dept.id == root.id, root.descendants_filter()),
            )
            .order_by(Dept.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_names(self, dept_ids: Collection[int]) -> dict[int, str]:
        """批量取部门名，避免用户列表逐行查询。"""
        if not dept_ids:
            return {}
        stmt = select(Dept.id, Dept.dept_name).where(
            Dept.id.in_(dept_ids),
            Dept.del_flag == DelFlag.EXISTS,
        )
        return dict((await self._session.execute(stmt)).all())

    async def find_for_tree(
        self,
        *,
        dept_id: int | None = None,
        parent_id: int | None = None,
        dept_name: str | None = None,
        dept_category: str | None = None,
        status: Status | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        dept_ids: Collection[int] | None = None,
    ) -> list[Dept]:
        """按管理端条件查询构造部门树所需的节点。"""
        if dept_ids is not None and not dept_ids:
            return []

        stmt = select(Dept).where(Dept.del_flag == DelFlag.EXISTS)
        if dept_id is not None:
            stmt = stmt.where(Dept.id == dept_id)
        if parent_id is not None:
            stmt = stmt.where(Dept.parent_id == parent_id)
        if dept_name:
            stmt = stmt.where(Dept.dept_name.contains(dept_name, autoescape=True))
        if dept_category:
            stmt = stmt.where(Dept.dept_category.contains(dept_category, autoescape=True))
        if status is not None:
            stmt = stmt.where(Dept.status == status)
        # RuoYi 只有开始、结束时间同时存在时才拼 between。
        if created_from is not None and created_to is not None:
            stmt = stmt.where(Dept.created_at.between(created_from, created_to))
        if dept_ids is not None:
            stmt = stmt.where(Dept.id.in_(dept_ids))

        stmt = stmt.order_by(Dept.ancestors, Dept.parent_id, Dept.order_num, Dept.id)
        return list((await self._session.scalars(stmt)).all())

"""部门表的持久化。

软删除条件没有全局过滤器，每条查询都要自己带上，所以语句只收敛在这个文件里。租户条件是
自动补的（`infra/db/scoping.py`），但 `find_name` 跑在登录途中，那时还没有租户上下文，补不
上——它按主键点查，拿到的是登录时刚认过的那个人自己的部门。

写方法只 flush 不 commit，事务边界在用例上。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.data_scope import DataScopeColumns, apply_data_scope
from app.infra.db.mixins import DelFlag
from app.modules.dept.listing import DeptCriteria
from app.modules.dept.models import Dept
from app.shared.enums import Status

# 对应 RuoYi `SysDeptMapper` 上的 `@DataPermission({@DataColumn(key = "deptName", value =
# "dept_id")})`。只有部门列：部门行没有"属于谁"这回事，落到"仅本人"那档上整条查询恒假。
_DATA_SCOPE = DataScopeColumns(dept=Dept.id)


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

    async def find_by_id(self, dept_id: int) -> Dept | None:
        """按主键取整行，删掉的和不存在的都返回 None。

        不用 `session.get`：那条走标识映射，绕开 del_flag 条件，删掉的部门照样能拿回来。
        """
        stmt = select(Dept).where(Dept.id == dept_id, Dept.del_flag == DelFlag.EXISTS)
        return await self._session.scalar(stmt)

    async def find_subtree_ids(self, dept_id: int) -> list[int]:
        """取本部门和所有子孙部门 id，部门不存在或已删除时返回空列表。"""
        root = await self.find_by_id(dept_id)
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

    async def find_checked_ids(self, dept_ids: Collection[int], *, leaf_only: bool) -> list[int]:
        """把授权到的部门 id 收成前端树上该勾中的那些。

        顺带滤掉已经不存在的部门：授权数据里可能留着早就被删掉的 id，原样回给前端会让树勾不上
        任何东西，也看不出是哪一条的问题。

        `leaf_only` 对应角色上的"部门树选择项关联显示"。开着的时候只回末级节点，父节点由前端
        按子节点自己算出来；父节点也回过去的话，前端会把它下面没授权的兄弟节点一起勾上。
        """
        if not dept_ids:
            return []

        stmt = select(Dept.id).where(Dept.id.in_(dept_ids), Dept.del_flag == DelFlag.EXISTS)
        if leaf_only:
            parents = select(Dept.parent_id).where(
                Dept.id.in_(dept_ids), Dept.del_flag == DelFlag.EXISTS
            )
            stmt = stmt.where(Dept.id.not_in(parents))

        stmt = stmt.order_by(Dept.parent_id, Dept.order_num, Dept.id)
        return list((await self._session.scalars(stmt)).all())

    async def find_names(self, dept_ids: Collection[int]) -> dict[int, str]:
        """批量取部门名，避免用户列表逐行查询。"""
        if not dept_ids:
            return {}
        stmt = select(Dept.id, Dept.dept_name).where(
            Dept.id.in_(dept_ids),
            Dept.del_flag == DelFlag.EXISTS,
        )
        return dict((await self._session.execute(stmt)).tuples().all())

    async def find_all(
        self, criteria: DeptCriteria, *, dept_ids: Collection[int] | None = None
    ) -> list[Dept]:
        """按管理端条件查部门，平铺返回。列表接口和部门树都用它。

        `dept_ids` 是用例把 `criteria.belong_dept_id` 展开之后的结果，给 None 表示不限制，
        给空集合就是一条都没有。
        """
        if dept_ids is not None and not dept_ids:
            return []

        stmt = select(Dept).where(Dept.del_flag == DelFlag.EXISTS)
        if criteria.dept_id is not None:
            stmt = stmt.where(Dept.id == criteria.dept_id)
        if criteria.parent_id is not None:
            stmt = stmt.where(Dept.parent_id == criteria.parent_id)
        if criteria.dept_name:
            stmt = stmt.where(Dept.dept_name.contains(criteria.dept_name, autoescape=True))
        if criteria.dept_category:
            stmt = stmt.where(Dept.dept_category.contains(criteria.dept_category, autoescape=True))
        if criteria.status is not None:
            stmt = stmt.where(Dept.status == criteria.status)
        # RuoYi 只有开始、结束时间同时存在时才拼 between。
        if criteria.created_from is not None and criteria.created_to is not None:
            stmt = stmt.where(Dept.created_at.between(criteria.created_from, criteria.created_to))
        if dept_ids is not None:
            stmt = stmt.where(Dept.id.in_(dept_ids))

        stmt = stmt.order_by(Dept.ancestors, Dept.parent_id, Dept.order_num, Dept.id)
        return list((await self._session.scalars(apply_data_scope(stmt, _DATA_SCOPE))).all())

    async def count_visible(self, dept_id: int) -> int:
        """按数据权限过滤之后还看不看得见这个部门，对应 RuoYi 的 `countDeptById`。

        不存在和看不见都是 0。用"过滤完还剩几行"反推越权是 RuoYi 的做法，好处是判定和列表用
        的是同一套条件，不会出现列表里看得见、点进去说没权限。
        """
        stmt = (
            select(func.count())
            .select_from(Dept)
            .where(Dept.id == dept_id, Dept.del_flag == DelFlag.EXISTS)
        )
        return await self._session.scalar(apply_data_scope(stmt, _DATA_SCOPE)) or 0

    async def find_enabled(self, dept_ids: Collection[int] | None = None) -> list[Dept]:
        """下拉选择框要的那些部门：没停用的。给 None 表示全都要。"""
        if dept_ids is not None and not dept_ids:
            return []

        stmt = select(Dept).where(
            Dept.del_flag == DelFlag.EXISTS,
            Dept.status == Status.NORMAL,
        )
        if dept_ids is not None:
            stmt = stmt.where(Dept.id.in_(dept_ids))

        stmt = stmt.order_by(Dept.ancestors, Dept.parent_id, Dept.order_num, Dept.id)
        return list((await self._session.scalars(stmt)).all())

    async def find_descendants(self, dept: Dept) -> list[Dept]:
        """取一个部门的全部子孙（不含自己）。移动部门之后要挨个重写它们的 ancestors。"""
        stmt = select(Dept).where(Dept.del_flag == DelFlag.EXISTS, dept.descendants_filter())
        return list((await self._session.scalars(stmt)).all())

    async def exists_name(self, *, parent_id: int, dept_name: str, exclude_id: int | None) -> bool:
        """同一个上级下有没有重名的。改自己的时候要把自己排除掉。

        删掉的部门不算重名：软删除之后重建同名部门是常见操作。
        """
        stmt = select(Dept.id).where(
            Dept.del_flag == DelFlag.EXISTS,
            Dept.parent_id == parent_id,
            Dept.dept_name == dept_name,
        )
        if exclude_id is not None:
            stmt = stmt.where(Dept.id != exclude_id)
        return await self._session.scalar(stmt.limit(1)) is not None

    async def has_children(self, dept_id: int) -> bool:
        """下面还挂着没删的子部门吗。只看直接下级，和 RuoYi 一致。"""
        stmt = select(Dept.id).where(
            Dept.del_flag == DelFlag.EXISTS,
            Dept.parent_id == dept_id,
        )
        return await self._session.scalar(stmt.limit(1)) is not None

    async def count_normal_descendants(self, dept: Dept) -> int:
        """子孙里还有几个是启用状态。停用一个部门前要问它。"""
        stmt = (
            select(func.count())
            .select_from(Dept)
            .where(
                Dept.del_flag == DelFlag.EXISTS,
                Dept.status == Status.NORMAL,
                dept.descendants_filter(),
            )
        )
        return await self._session.scalar(stmt) or 0

    async def add(self, dept: Dept) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(dept)
        await self._session.flush()

    async def enable(self, dept_ids: Collection[int]) -> None:
        """把这些部门置成启用，不提交。

        启用一个子部门时要顺带把它的祖先都启用，否则前端能看到一个挂在停用目录下的可用部门。
        """
        if not dept_ids:
            return
        stmt = (
            update(Dept)
            .where(Dept.id.in_(dept_ids), Dept.del_flag == DelFlag.EXISTS)
            .values(status=Status.NORMAL)
        )
        await self._session.execute(stmt)

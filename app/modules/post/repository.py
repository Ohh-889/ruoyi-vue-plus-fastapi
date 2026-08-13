"""岗位表的持久化。

`sys_post` 没有软删除列（和 RuoYi 一致），所以这里的语句一个隐含条件都没有，看到什么就是
什么。租户条件是自动补的（`infra/db/scoping.py`），下面因此看不到 tenant_id。

默认按 post_sort 升序，岗位列表和下拉框都按配置的顺序显示。post_sort 允许重复，所以再按主键
兜一层，否则同一个排序值的几条记录翻页时会重复出现或者整条漏掉。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortItem
from app.infra.db.data_scope import DataScopeColumns, apply_data_scope
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.post.listing import PostCriteria
from app.modules.post.models import Post
from app.shared.enums import Status

# 对应 RuoYi `SysPostMapper` 上的 `@DataPermission({deptName → dept_id, userName → create_by})`。
# 列表按它过滤，按 id 改删由用例入口的 `_ensure_visible` 走 `count_visible` 挡（RuoYi 的几个
# 控制器里没有 checkPostDataScope，那边按 id 改删是够得着别人的岗位的）。
_DATA_SCOPE = DataScopeColumns(dept=Post.dept_id, user=Post.create_by)

_SORT_COLUMNS = {
    "postId": Post.id,
    "deptId": Post.dept_id,
    "postCode": Post.post_code,
    "postCategory": Post.post_category,
    "postName": Post.post_name,
    "postSort": Post.post_sort,
    "status": Post.status,
    "createTime": Post.created_at,
}


def _filtered(criteria: PostCriteria, dept_ids: Collection[int] | None) -> Select[tuple[Post]]:
    """把筛选条件拼成 where。

    编码、类别、名称是模糊匹配，空串当成没填（和 RuoYi 的 `isNotBlank` 一致）；状态是等值
    匹配。
    """
    stmt = select(Post)
    if criteria.post_code:
        stmt = stmt.where(Post.post_code.contains(criteria.post_code, autoescape=True))
    if criteria.post_category:
        stmt = stmt.where(Post.post_category.contains(criteria.post_category, autoescape=True))
    if criteria.post_name:
        stmt = stmt.where(Post.post_name.contains(criteria.post_name, autoescape=True))
    if criteria.status is not None:
        stmt = stmt.where(Post.status == criteria.status)
    # RuoYi 只有开始、结束时间同时存在时才拼 between。
    if criteria.created_from is not None and criteria.created_to is not None:
        stmt = stmt.where(Post.created_at.between(criteria.created_from, criteria.created_to))
    if criteria.dept_id is not None:
        stmt = stmt.where(Post.dept_id == criteria.dept_id)
    elif dept_ids is not None:
        stmt = stmt.where(Post.dept_id.in_(dept_ids))
    return stmt


def _ordered(stmt: Select[tuple[Post]], sort: tuple[SortItem, ...]) -> Select[tuple[Post]]:
    """按前端要求排序，没要求就按显示顺序。主键兜底由 `apply_sort` 补。"""
    return apply_sort(
        stmt,
        sort,
        columns=_SORT_COLUMNS,
        tiebreak_field="postId",
        default=(Post.post_sort,),
    )


class PostRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def exists_in_dept(self, dept_id: int) -> bool:
        """这个部门下还有没有岗位。"""
        stmt = select(Post.id).where(Post.dept_id == dept_id).limit(1)
        return await self._session.scalar(stmt) is not None

    async def find_by_id(self, post_id: int) -> Post | None:
        """按主键取整行，找不到返回 None。别的租户的 id 同样取不到，条件补在这上面。"""
        return await self._session.get(Post, post_id)

    async def find_by_ids(self, post_ids: Collection[int]) -> list[Post]:
        """按一串 id 取整行。停用的也取，删除用例要靠它算出哪些 id 根本不存在。"""
        if not post_ids:
            return []
        stmt = select(Post).where(Post.id.in_(post_ids)).order_by(Post.post_sort, Post.id)
        return list((await self._session.scalars(stmt)).all())

    async def find_existing_ids(self, post_ids: Collection[int]) -> set[int]:
        """这批 id 里哪些是本租户真实存在的岗位。给人挂岗位前用它挡掉不存在的 id。"""
        if not post_ids:
            return set()
        stmt = select(Post.id).where(Post.id.in_(post_ids))
        return set((await self._session.scalars(stmt)).all())

    async def find_visible_ids(self, post_ids: Collection[int]) -> set[int]:
        """这批 id 里当前账号够得着的那些，对应 RuoYi 的 `selectPostCount`。

        和 `find_existing_ids` 分成两条查询：那条回答"这个岗位还在不在"，打错的 id 该报不
        存在，报成越权会让人以为自己权限不够，去找管理员加权限。
        """
        if not post_ids:
            return set()
        stmt = select(Post.id).where(Post.id.in_(post_ids))
        return set((await self._session.scalars(apply_data_scope(stmt, _DATA_SCOPE))).all())

    async def find_selectable(self, post_ids: Collection[int]) -> list[Post]:
        """下拉框按 id 取岗位，停用的不给：那些岗位不该再出现在可选项里。"""
        if not post_ids:
            return []
        stmt = (
            select(Post)
            .where(Post.id.in_(post_ids), Post.status == Status.NORMAL)
            .order_by(Post.post_sort, Post.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_all(
        self, criteria: PostCriteria, *, dept_ids: Collection[int] | None = None
    ) -> list[Post]:
        """按条件查岗位，不分页。

        `dept_ids` 是"归属部门"展开出来的那串 id，None 表示没按它筛。给了空集合就是一条都
        没有：那个部门不存在或者已删除，这时回全量会让操作者以为筛选没生效。
        """
        if dept_ids is not None and not dept_ids:
            return []
        stmt = _ordered(_filtered(criteria, dept_ids), criteria.sort)
        return list((await self._session.scalars(apply_data_scope(stmt, _DATA_SCOPE))).all())

    async def page(
        self,
        criteria: PostCriteria,
        window: PageWindow,
        *,
        dept_ids: Collection[int] | None = None,
    ) -> PageResult[Post]:
        """按条件分页查岗位。"""
        if dept_ids is not None and not dept_ids:
            return PageResult(records=[], total=0)
        stmt = _ordered(_filtered(criteria, dept_ids), criteria.sort)
        return await paginate_scalars(self._session, apply_data_scope(stmt, _DATA_SCOPE), window)

    async def count_visible(self, post_id: int) -> int:
        """按数据权限过滤之后还看不看得见这个岗位。

        不存在和看不见都是 0。用"过滤完还剩几行"反推越权，判定和列表用的是同一套条件，不会
        出现列表里看得见、点进去说没权限。

        `find_by_id` 不带这个条件：那条是取行本身，用例已经先过了这里，再过滤一次只会把
        "看不见"报成"不存在"。
        """
        stmt = select(func.count()).select_from(Post).where(Post.id == post_id)
        return await self._session.scalar(apply_data_scope(stmt, _DATA_SCOPE)) or 0

    async def exists_name(self, *, dept_id: int, post_name: str, exclude_id: int | None) -> bool:
        """同一个部门下有没有重名的岗位。改自己的时候要把自己排除掉。"""
        conditions = [Post.dept_id == dept_id, Post.post_name == post_name]
        if exclude_id is not None:
            conditions.append(Post.id != exclude_id)
        return bool(await self._session.scalar(select(exists().where(*conditions))))

    async def exists_code(self, *, post_code: str, exclude_id: int | None) -> bool:
        """岗位编码有没有被占。不带部门条件，编码在整个租户内唯一。"""
        conditions = [Post.post_code == post_code]
        if exclude_id is not None:
            conditions.append(Post.id != exclude_id)
        return bool(await self._session.scalar(select(exists().where(*conditions))))

    async def add(self, post: Post) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(post)
        await self._session.flush()

    async def delete_by_ids(self, post_ids: Collection[int]) -> None:
        """物理删除，不提交。岗位表没有软删除列，和 RuoYi 一致。"""
        if not post_ids:
            return
        await self._session.execute(delete(Post).where(Post.id.in_(post_ids)))

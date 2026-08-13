"""岗位模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

部门名和"岗位下还有没有人"都在别的上下文里，各自走对方的用例入口：部门名和归属部门的子树
问 `DeptService`，岗位有没有人挂着问 `UserService`（`sys_user_post` 在 user 那边）。

"部门下还有没有岗位"那条反向判断不在这个类上，在 `occupancy.py`：部门模块要用它，而这个类
自己依赖部门模块，接在一起对象图就成环了。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, iter_pages
from app.modules.dept.service import DeptService
from app.modules.post.constants import EXPORT_PAGE_SIZE
from app.modules.post.exceptions import (
    PostAssignedToUser,
    PostCodeDuplicated,
    PostDataScopeDenied,
    PostDisableRejected,
    PostNameDuplicated,
    PostNotFound,
)
from app.modules.post.listing import PostCriteria
from app.modules.post.models import Post
from app.modules.post.repository import PostRepository
from app.modules.user.service import UserService
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class PostDraft:
    """新增和修改共用的入参。默认值和建表时的默认值一致。"""

    dept_id: int
    post_code: str
    post_name: str
    post_sort: int
    post_category: str | None = None
    status: Status = Status.NORMAL
    remark: str | None = None


@dataclass(frozen=True, slots=True)
class PostView:
    """一个岗位的对外视图。`dept_name` 是查部门表补上的，部门已删除时是空串。"""

    id: int
    dept_id: int
    post_code: str
    post_name: str
    post_category: str | None
    post_sort: int
    status: str
    remark: str | None
    created_at: datetime | None
    dept_name: str


def _apply(post: Post, draft: PostDraft) -> Post:
    """把入参写到岗位行上。新增和修改共用，漏字段的话两边会各漏各的。"""
    post.dept_id = draft.dept_id
    post.post_code = draft.post_code
    post.post_name = draft.post_name
    post.post_category = draft.post_category
    post.post_sort = draft.post_sort
    post.status = draft.status
    post.remark = draft.remark
    return post


def _view(post: Post, dept_name: str) -> PostView:
    return PostView(
        id=post.id,
        dept_id=post.dept_id,
        post_code=post.post_code,
        post_name=post.post_name,
        post_category=post.post_category,
        post_sort=post.post_sort,
        status=post.status,
        remark=post.remark,
        created_at=post.created_at,
        dept_name=dept_name,
    )


class PostService:
    def __init__(
        self,
        session: AsyncSession,
        repository: PostRepository,
        depts: DeptService,
        users: UserService,
    ) -> None:
        self._session = session
        self._repository = repository
        self._depts = depts
        self._users = users

    async def list_posts(self, criteria: PostCriteria, page: PageWindow) -> PageResult[PostView]:
        """分页查岗位，并批量补齐部门名。"""
        result = await self._repository.page(
            criteria, page, dept_ids=await self._belong_dept_ids(criteria)
        )
        return PageResult(records=await self._views(result.records), total=result.total)

    def iter_export_pages(
        self, criteria: PostCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[PostView]]:
        """按页交出导出数据，整张表不同时进内存。"""
        return iter_pages(lambda window: self.list_posts(criteria, window), size=size)

    async def options(self, *, dept_id: int | None, post_ids: Sequence[int]) -> list[PostView]:
        """岗位下拉框。给部门就取那个部门的岗位，给 id 就按 id 取，都没给是空列表。

        两条路的口径不一样，都是 RuoYi 的行为：按部门取时停用的岗位也回，那是岗位管理页在
        用，看得见才知道某个岗位为什么选不了；按 id 取时只回正常的，那是用户表单回显，停用的
        岗位不该再出现在可选项里。
        """
        if dept_id is not None:
            return await self._views(await self._repository.find_all(PostCriteria(dept_id=dept_id)))
        if post_ids:
            return await self._views(await self._repository.find_selectable(post_ids))
        return []

    async def views_of(self, post_ids: Collection[int]) -> list[PostView]:
        """按 id 取岗位。停用的也回：这是回显某个人身上挂着什么，不是给他挑新的。

        挂着的停用岗位在界面上凭空消失的话，操作者会以为那个人没有它。
        """
        return await self._views(await self._repository.find_by_ids(post_ids))

    async def existing_ids(self, post_ids: Collection[int]) -> set[int]:
        """这批 id 里哪些是还在的岗位。user 模块给人挂岗位前要问它。"""
        return await self._repository.find_existing_ids(post_ids)

    async def ensure_assignable(self, post_ids: Collection[int]) -> None:
        """这批岗位够不够得着，够不着就抛。user 模块给人挂岗位前走这里。

        对应 RuoYi `insertUserPost` 里那句 `selectPostCount(postIds) != postIds.size()`。
        不判存在性：调用方拿这批 id 报的是"选中的岗位不存在，请刷新后重试"，混进来的话一个
        打错的 id 会被说成越权。
        """
        if not post_ids:
            return
        visible = await self._repository.find_visible_ids(post_ids)
        denied = [post_id for post_id in post_ids if post_id not in visible]
        if denied:
            raise PostDataScopeDenied(denied[0])

    async def get(self, post_id: int) -> PostView:
        """按 id 取一个岗位，没有就抛 `PostNotFound`，够不着就抛 `PostDataScopeDenied`。

        管理端的详情走这里，所以它过数据权限。别的模块回显某个人身上挂着什么用 `views_of`，
        那条不过：挂着的岗位在界面上凭空消失比看见一个别的部门的岗位名更糟。
        """
        post = await self._require(post_id)
        return _view(post, await self._depts.name_of(post.dept_id))

    async def create(self, draft: PostDraft) -> PostView:
        """新增岗位。一次调用一个事务。"""
        post = _apply(Post(), draft)
        await self._ensure_unique(post, post_id=None)

        await self._repository.add(post)
        # 建完自己得看得见：数据范围限在本部门的人往别的部门塞岗位，那边的管理员会在自己的
        # 列表里看到一个不知道谁建的岗位。判定放在 add 之后，因为条件是一组 SQL，得先有行才
        # 问得出来；没提交，抛出去这一行跟着回滚。
        await self._ensure_visible(post.id)
        await self._session.commit()
        # 回读一次才有 created_at：它是数据库的 CURRENT_TIMESTAMP，MySQL 又不支持
        # INSERT ... RETURNING，写完这一列在实例上仍是空的。不显式取，读它的时候会触发一次
        # 惰性加载，异步下直接抛 MissingGreenlet —— 而那时行已经提交了，客户端看到 500 但
        # 岗位其实建成功了。
        await self._session.refresh(post)
        return _view(post, await self._depts.name_of(post.dept_id))

    async def update(self, post_id: int, draft: PostDraft) -> PostView:
        """修改岗位。一次调用一个事务。

        先拿一份没进会话的副本去校验，过了再写回那一行：直接改实体的话，校验语句触发的
        autoflush 会先把改动刷进库，查重看到的就是改完之后的样子。
        """
        post = await self._require(post_id)
        await self._ensure_unique(_apply(Post(), draft), post_id=post_id)
        if draft.status == Status.DISABLED and await self._users.assigned_post_ids([post_id]):
            # 停用等于把这个岗位从所有下拉框里摘掉，可挂着它的人还在。先把人调走再停用。
            raise PostDisableRejected(post_id, post.post_name)

        moved = post.dept_id != draft.dept_id
        _apply(post, draft)
        if moved:
            # 改归属要对新部门再判一次，理由和新增那条一样。先 flush，条件读的是改完的 dept_id。
            await self._session.flush()
            await self._ensure_visible(post_id)
        await self._session.commit()
        return _view(post, await self._depts.name_of(post.dept_id))

    async def delete(self, post_ids: Sequence[int]) -> None:
        """删一批岗位。一次调用一个事务，有一条过不了就整批都不删。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的岗位已经
        不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
        """
        posts = await self._repository.find_by_ids(post_ids)
        found = {post.id for post in posts}
        missing = [post_id for post_id in post_ids if post_id not in found]
        if missing:
            raise PostNotFound(missing[0])

        for post in posts:
            await self._ensure_visible(post.id)

        assigned = await self._users.assigned_post_ids(found)
        if assigned:
            blocked = next(post for post in posts if post.id in assigned)
            raise PostAssignedToUser(blocked.id, blocked.post_name)

        await self._repository.delete_by_ids(post_ids)
        await self._session.commit()

    async def _require(self, post_id: int) -> Post:
        """取一行够得着的岗位。详情和修改都从这里进。"""
        post = await self._repository.find_by_id(post_id)
        if post is None:
            raise PostNotFound(post_id)
        # 排在存在性之后：`count_visible` 分不出"不存在"和"看不见"，先校验的话一个打错的 id
        # 会报成没权限。
        await self._ensure_visible(post_id)
        return post

    async def _ensure_visible(self, post_id: int) -> None:
        """这个岗位在不在当前账号的数据权限范围内，不在就抛。

        权限码只回答"能不能改岗位"，回答不了"能不能改这个岗位"。超管不特判：他的数据权限
        上下文本来就是空的，那条 count 不带任何过滤条件。
        """
        if await self._repository.count_visible(post_id) == 0:
            raise PostDataScopeDenied(post_id)

    async def _ensure_unique(self, post: Post, *, post_id: int | None) -> None:
        """新增和修改共用的两条查重。`post_id` 为 None 表示这是新增。

        岗位名只在同一个部门内不重复（两个部门各有一个"经理"是正常的），岗位编码在整个租户内
        不重复。
        """
        if await self._repository.exists_name(
            dept_id=post.dept_id, post_name=post.post_name, exclude_id=post_id
        ):
            raise PostNameDuplicated(post.post_name, post.dept_id)
        if await self._repository.exists_code(post_code=post.post_code, exclude_id=post_id):
            raise PostCodeDuplicated(post.post_code)

    async def _belong_dept_ids(self, criteria: PostCriteria) -> list[int] | None:
        """把"归属部门"展开成它和它的子孙部门。给了单部门筛选就不管它，和 RuoYi 的优先级一致。"""
        if criteria.dept_id is not None or criteria.belong_dept_id is None:
            return None
        return await self._depts.subtree_ids(criteria.belong_dept_id)

    async def _views(self, posts: Collection[Post]) -> list[PostView]:
        """一次把部门名查齐，不逐行去问。"""
        names = await self._depts.names_of({post.dept_id for post in posts})
        return [_view(post, names.get(post.dept_id, "")) for post in posts]

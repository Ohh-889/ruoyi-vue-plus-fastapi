"""部门模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

读和写分成两个类：

- `DeptService` —— 查询。user、role、post 都在用它。
- `DeptAdminService` —— 部门管理的增删改，写完回读一次，返回的东西和详情接口一模一样。

分开不是为了 CQRS 好看，是被依赖方向逼的：停用和删除要先问"这个部门下还有没有人、有没有
岗位"，而 user 和 post 模块装配自己的 service 时又要用部门查询。两件事塞进同一个类，对象图
就成了环，连测试里都构造不出来。

跨模块要的东西一律走 `ports.py` 的 Protocol，实现是对方模块里那个只碰自己表的窄入口
（`occupancy.py` / `directory.py`），在 `dependencies.py` 接上。
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.redis import PrefixedRedis
from app.modules.dept.cache import invalidate_subtree_cache
from app.modules.dept.constants import DEFAULT_DEPT_ID, ROOT_DEPT_ID
from app.modules.dept.exceptions import (
    DefaultDeptProtected,
    DeptDataScopeDenied,
    DeptHasChildren,
    DeptHasNormalChildren,
    DeptHasPosts,
    DeptHasUsers,
    DeptNameDuplicated,
    DeptNotFound,
    DeptParentIsSelf,
    ParentDeptDisabled,
)
from app.modules.dept.listing import DeptCriteria
from app.modules.dept.models import Dept
from app.modules.dept.ports import DeptOccupancy, UserNames
from app.modules.dept.repository import DeptRepository
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class DeptDraft:
    """新增和修改共用的入参。默认值和建表时的默认值一致。"""

    dept_name: str
    order_num: int
    parent_id: int = ROOT_DEPT_ID
    dept_category: str | None = None
    leader: int | None = None
    phone: str | None = None
    email: str | None = None
    status: Status = Status.NORMAL


@dataclass(frozen=True, slots=True)
class DeptView:
    """一个部门的对外视图。

    `parent_name` 只有详情接口填得出来（要多查一行），列表里是 None：前端手里已经有整棵树，
    自己对得出父节点名，为每一行多查一次是 N+1。

    `leader_name` 是负责人那个 user_id 对应的昵称，人已注销或者没设负责人时是 None。
    """

    id: int
    parent_id: int
    ancestors: str
    dept_name: str
    dept_category: str | None
    order_num: int
    leader: int | None
    phone: str | None
    email: str | None
    status: str
    created_at: datetime | None
    parent_name: str | None = None
    leader_name: str | None = None


@dataclass(slots=True)
class DeptTreeNode:
    """部门下拉树节点。"""

    id: int
    parent_id: int
    label: str
    weight: int
    disabled: bool
    children: list[DeptTreeNode] = field(default_factory=list)


def _view(
    dept: Dept, *, parent_name: str | None = None, leader_name: str | None = None
) -> DeptView:
    return DeptView(
        id=dept.id,
        parent_id=dept.parent_id,
        ancestors=dept.ancestors,
        dept_name=dept.dept_name,
        dept_category=dept.dept_category,
        order_num=dept.order_num,
        leader=dept.leader,
        phone=dept.phone,
        email=dept.email,
        status=dept.status,
        created_at=dept.created_at,
        parent_name=parent_name,
        leader_name=leader_name,
    )


def _apply(dept: Dept, draft: DeptDraft) -> Dept:
    """把入参写到部门行上。新增和修改共用，漏字段的话两边会各漏各的。

    不碰 parent_id 和 ancestors：那两列只能一起改，走 `Dept.attach_to()`。
    """
    dept.dept_name = draft.dept_name
    dept.dept_category = draft.dept_category
    dept.order_num = draft.order_num
    dept.leader = draft.leader
    dept.phone = draft.phone
    dept.email = draft.email
    dept.status = draft.status
    return dept


class DeptService:
    """部门查询。别的模块拿到的就是这个类。"""

    def __init__(self, repository: DeptRepository, users: UserNames) -> None:
        self._repository = repository
        self._users = users

    async def name_of(self, dept_id: int | None) -> str:
        """部门名，没有部门或者部门已删除都返回空串。

        不抛异常：调用它的是登录流程，为一个只用来显示的名字让人登不进来不值当。
        用户的 dept_id 本来就允许为空（管理员建号时可以不选部门）。
        """
        if dept_id is None:
            return ""
        return await self._repository.find_name(dept_id) or ""

    async def subtree_ids(self, dept_id: int) -> list[int]:
        """用户、岗位等列表按部门筛选时使用，结果包含传入部门自己。"""
        return await self._repository.find_subtree_ids(dept_id)

    async def names_of(self, dept_ids: Collection[int]) -> dict[int, str]:
        """批量取得部门名，已删除或不存在的部门不出现在结果里。"""
        return await self._repository.find_names(dept_ids)

    async def checked_ids(self, dept_ids: Collection[int], *, leaf_only: bool) -> list[int]:
        """把一批授权到的部门 id 收成部门树上该勾中的那些。

        角色的数据权限回显要它：授权数据里存的是原始 id，能不能直接勾还得看部门在不在、
        父子节点关不关联显示。
        """
        return await self._repository.find_checked_ids(dept_ids, leaf_only=leaf_only)

    async def ensure_visible(self, dept_id: int | None) -> None:
        """这个部门在不在当前账号的数据权限范围内，不在就抛。对应 RuoYi 的 `checkDeptDataScope`。

        权限码只回答"能不能改部门"，回答不了"能不能改这个部门"，所以每个拿部门 id 说事的用例
        入口都要过这一道。`None` 直接放行，和 RuoYi 一样：没给 id 就没有要校验的对象。

        超管不特判。他的数据权限上下文本来就是空的，下面那条 count 不带任何过滤条件。
        """
        if dept_id is None:
            return
        if await self._repository.count_visible(dept_id) == 0:
            raise DeptDataScopeDenied(dept_id)

    async def get_within_scope(self, dept_id: int) -> DeptView:
        """详情接口用：取详情，并确认这个部门看得见。

        先取后校验，不是反过来：`count_visible` 分不出"不存在"和"看不见"，先校验的话一个打错的
        id 会报成没权限。所有调用 `ensure_visible` 的地方都是这个顺序。

        内部回读不走它。新建出来的部门未必落在建它的人的可见范围里（自定义数据权限没勾中它），
        那时回读会变成越权，保存成功却报 403。
        """
        view = await self.get(dept_id)
        await self.ensure_visible(dept_id)
        return view

    async def get(self, dept_id: int) -> DeptView:
        """按 id 取一个部门，没有就抛 `DeptNotFound`。顺带把上级部门名和负责人名查出来。"""
        dept = await self._repository.find_by_id(dept_id)
        if dept is None:
            raise DeptNotFound(dept_id)
        leaders = await self._leader_names([dept])
        return _view(
            dept,
            parent_name=await self._repository.find_name(dept.parent_id),
            leader_name=leaders.get(dept.leader or 0),
        )

    async def list_depts(self, criteria: DeptCriteria) -> list[DeptView]:
        """按条件查部门，平铺返回。前端按 parentId 自己组树。"""
        return await self._views(await self._find(criteria))

    async def list_excluding_subtree(self, dept_id: int) -> list[DeptView]:
        """全部部门，去掉指定部门和它的子孙。

        选上级部门的下拉框用它：把自己和自己的下级留在候选里，选中就成环了。在内存里滤而不是
        拼 SQL，因为要排除的是"祖先链里出现过它"，而 ancestors 是个字符串列。
        """
        return await self._views(
            [
                dept
                for dept in await self._find(DeptCriteria())
                if dept.id != dept_id and dept_id not in dept.ancestor_ids
            ]
        )

    async def list_enabled(self, dept_ids: Collection[int] | None = None) -> list[DeptView]:
        """下拉选择框要的部门。给 None 表示不限定 id。"""
        return await self._views(await self._repository.find_enabled(dept_ids))

    async def tree(self, criteria: DeptCriteria) -> list[DeptTreeNode]:
        """查询部门并构造支持筛选结果缺失父节点的多根树。"""
        depts = await self._find(criteria)
        nodes = {
            dept.id: DeptTreeNode(
                id=dept.id,
                parent_id=dept.parent_id,
                label=dept.dept_name,
                weight=dept.order_num,
                disabled=dept.status == Status.DISABLED,
            )
            for dept in depts
        }
        roots: list[DeptTreeNode] = []
        for dept in depts:
            node = nodes[dept.id]
            parent = nodes.get(dept.parent_id)
            if parent is None:
                roots.append(node)
            else:
                parent.children.append(node)
        return roots

    async def _find(self, criteria: DeptCriteria) -> list[Dept]:
        """把"归属部门"这一条筛选展开成一串 id，再交给仓储。"""
        dept_ids = None
        if criteria.belong_dept_id is not None:
            dept_ids = await self._repository.find_subtree_ids(criteria.belong_dept_id)
        return await self._repository.find_all(criteria, dept_ids=dept_ids)

    async def _views(self, depts: Sequence[Dept]) -> list[DeptView]:
        """一次把负责人的名字查齐，不逐行去问 user 模块。"""
        leaders = await self._leader_names(depts)
        return [_view(dept, leader_name=leaders.get(dept.leader or 0)) for dept in depts]

    async def _leader_names(self, depts: Sequence[Dept]) -> dict[int, str]:
        """这批部门的负责人各自叫什么。没设负责人的部门不参与查询。"""
        return await self._users.nicknames_of(
            {dept.leader for dept in depts if dept.leader is not None}
        )


class DeptAdminService:
    """部门管理的增删改。一次调用一个事务。"""

    def __init__(
        self,
        session: AsyncSession,
        repository: DeptRepository,
        queries: DeptService,
        users: DeptOccupancy,
        posts: DeptOccupancy,
        redis: PrefixedRedis,
    ) -> None:
        self._session = session
        self._repository = repository
        self._queries = queries
        self._users = users
        self._posts = posts
        self._redis = redis

    async def create(self, draft: DeptDraft) -> DeptView:
        """新增部门。返回的东西和 `GET /{deptId}` 一模一样，前端保存完不用再拉一次。"""
        await self._ensure_name_free(draft, exclude_id=None)
        parent = await self._require_parent(draft.parent_id)
        if parent is not None and parent.status != Status.NORMAL:
            raise ParentDeptDisabled(parent.id)

        dept = _apply(Dept(), draft)
        dept.attach_to(parent)
        await self._repository.add(dept)
        await self._session.commit()
        await invalidate_subtree_cache(self._redis)
        # 回读一次才有 created_at：它是数据库的 CURRENT_TIMESTAMP，MySQL 又不支持
        # INSERT ... RETURNING，写完这一列在实例上仍是空的。会话开着 expire_on_commit=False
        # 时下面那条查询也不会重新填它——SELECT 命中标识映射，已经加载过的属性不覆盖。
        await self._session.refresh(dept)
        return await self._queries.get(dept.id)

    async def update(self, dept_id: int, draft: DeptDraft) -> DeptView:
        """修改部门。改了上级的话，整棵子树的 ancestors 跟着一起重写。"""
        dept = await self._require(dept_id)
        await self._queries.ensure_visible(dept_id)
        await self._ensure_name_free(draft, exclude_id=dept_id)
        if draft.parent_id == dept_id:
            raise DeptParentIsSelf(dept_id)
        if draft.status == Status.DISABLED:
            await self._ensure_can_disable(dept)

        if draft.parent_id != dept.parent_id:
            await self._move(dept, draft.parent_id)
        _apply(dept, draft)
        if draft.status == Status.NORMAL and not dept.is_root:
            # 祖先里有停用的话，这个部门启用了也只是挂在一条断掉的链上，前端的树里根本展不开。
            await self._repository.enable(dept.ancestor_ids)

        await self._session.commit()
        await invalidate_subtree_cache(self._redis)
        return await self._queries.get(dept_id)

    async def delete(self, dept_id: int) -> None:
        """软删一个部门。下面还有子部门、用户或岗位都不让删。"""
        if dept_id == DEFAULT_DEPT_ID:
            raise DefaultDeptProtected(dept_id)

        dept = await self._require(dept_id)
        if await self._repository.has_children(dept_id):
            raise DeptHasChildren(dept_id)
        if await self._users.exists_in_dept(dept_id):
            raise DeptHasUsers(dept_id)
        if await self._posts.exists_in_dept(dept_id):
            raise DeptHasPosts(dept_id)
        # 排在业务校验之后，和 RuoYi 的 `SysDeptController.remove` 一致：能给出更具体的理由时
        # 就别回一句笼统的没权限。
        await self._queries.ensure_visible(dept_id)

        dept.mark_deleted()
        await self._session.commit()
        await invalidate_subtree_cache(self._redis)

    async def _move(self, dept: Dept, parent_id: int) -> None:
        """把部门挂到新的上级下面，子孙的 ancestors 一起改。

        子孙必须先查出来：`attach_to()` 一改，`descendants_filter()` 用的就是新路径，再查
        一条都查不到，整棵子树会停在旧的 ancestors 上——按 ancestors 查子树和按 parent_id
        查直接下级会给出两套互相矛盾的结果，两边都不报错。
        """
        parent = await self._require_parent(parent_id)
        descendants = await self._repository.find_descendants(dept)
        old_path = dept.path

        dept.attach_to(parent)
        for child in descendants:
            child.ancestors = dept.path + child.ancestors[len(old_path) :]

    async def _require(self, dept_id: int) -> Dept:
        dept = await self._repository.find_by_id(dept_id)
        if dept is None:
            raise DeptNotFound(dept_id)
        return dept

    async def _require_parent(self, parent_id: int) -> Dept | None:
        """上级部门那一行。挂在根上时没有这一行，给 None。

        顺带挡挂靠越权：把部门挂到一个自己看不见的上级下面，等于凭空给自己开了一条通往那棵
        子树的路。RuoYi 只在 `updateDept` 改上级那一支里校验（`SysDeptServiceImpl` 里那句
        `checkDeptDataScope(dept.getParentId())`），这里连新增一起挡——新增走的是同一个洞，
        而候选上级本来就只该出现看得见的那些。
        """
        if parent_id == ROOT_DEPT_ID:
            return None
        parent = await self._require(parent_id)
        await self._queries.ensure_visible(parent_id)
        return parent

    async def _ensure_name_free(self, draft: DeptDraft, *, exclude_id: int | None) -> None:
        if await self._repository.exists_name(
            parent_id=draft.parent_id, dept_name=draft.dept_name, exclude_id=exclude_id
        ):
            raise DeptNameDuplicated(draft.dept_name, draft.parent_id)

    async def _ensure_can_disable(self, dept: Dept) -> None:
        """停用之前的两道拦：下面不能还有启用的子部门，也不能还有人。"""
        if await self._repository.count_normal_descendants(dept) > 0:
            raise DeptHasNormalChildren(dept.id)
        if await self._users.exists_in_dept(dept.id):
            raise DeptHasUsers(dept.id)

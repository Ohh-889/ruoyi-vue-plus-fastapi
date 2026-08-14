"""角色模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

读和写分成两个类：

- `RoleService` —— 查询。menu 模块在用它（"谁有哪些菜单"），构造不需要会话。
- `RoleAdminService` —— 角色管理的增删改和用户授权。

分开的理由和 dept 那边一样：写用例要问 user 模块"这个角色下还有没有人"，而查询这一路被 menu
模块依赖着，两件事塞进同一个类会让 menu 的对象图连带拖上一堆写侧的依赖。

"这个人挂着哪些角色"、"把人挂到角色上"都不在这里查和写：`sys_user_role` 属于 user 上下文，
本模块只经过它的用例入口。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, iter_pages
from app.infra.redis import PrefixedRedis
from app.modules.dept.listing import DeptCriteria
from app.modules.dept.service import DeptService, DeptTreeNode
from app.modules.role.cache import invalidate_custom_depts_cache
from app.modules.role.constants import (
    BUILTIN_ROLE_KEYS,
    EXPORT_PAGE_SIZE,
    SUPER_ADMIN_ROLE_ID,
    SUPER_ADMIN_ROLE_KEY,
    DataScope,
)
from app.modules.role.exceptions import (
    BuiltinRoleKeyReserved,
    RoleAssignedToUser,
    RoleDataScopeDenied,
    RoleDisableRejected,
    RoleKeyDuplicated,
    RoleMenuAncestorsMissing,
    RoleNameDuplicated,
    RoleNotFound,
    SelfRoleChangeRejected,
    SuperAdminRoleNotAssignable,
    SuperAdminRoleProtected,
)
from app.modules.role.listing import RoleCriteria
from app.modules.role.models import Role
from app.modules.role.ports import MenuHierarchy
from app.modules.role.repository import RoleRepository
from app.modules.user.service import UserService
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class RoleMenuSelection:
    """一个角色被授予的菜单，以及前端菜单树该怎么勾。"""

    menu_ids: list[int]
    # 勾选父节点时是否连带子节点。为真时前端只认末级节点，父节点由它自己按子节点算出来。
    check_strictly: bool


@dataclass(frozen=True, slots=True)
class RoleDeptTree:
    """分配数据权限的界面要的两样：整棵部门树 + 这个角色已经勾中的节点。"""

    checked_keys: list[int]
    depts: list[DeptTreeNode]


@dataclass(frozen=True, slots=True)
class RoleDraft:
    """新增和修改共用的入参。默认值和建表时的默认值一致。

    `menu_ids` 是这次要授予的菜单。每次保存提交的是一整棵树的勾选状态，不是增量。
    """

    role_name: str
    role_key: str
    role_sort: int
    data_scope: DataScope = DataScope.ALL
    menu_check_strictly: bool = True
    dept_check_strictly: bool = True
    status: Status = Status.NORMAL
    remark: str | None = None
    menu_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class DataScopeDraft:
    """分配数据权限的入参。

    只有这三样。RuoYi 的 `authDataScope` 收的是整个 SysRoleBo，但 MyBatis-Plus 的
    `updateById` 跳过 null 字段，前端那张表单又只填这几项，实际改动的就是它们。让名称、排序
    跟着一起改的话，一次"改数据权限"会把别人同时改的名称覆盖回去。
    """

    data_scope: DataScope
    dept_check_strictly: bool = True
    dept_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class RoleView:
    """一个角色的对外视图。"""

    id: int
    role_name: str
    role_key: str
    role_sort: int
    data_scope: str
    menu_check_strictly: bool
    dept_check_strictly: bool
    status: str
    remark: str | None
    created_at: datetime | None

    @property
    def is_super_admin(self) -> bool:
        return self.id == SUPER_ADMIN_ROLE_ID


@dataclass(frozen=True, slots=True)
class AssignableRole:
    """能挂到某个用户身上的一个角色，以及他现在挂没挂着。"""

    role: RoleView
    assigned: bool


@dataclass(frozen=True, slots=True)
class RoleDataScope:
    """一个角色的 id 和它配的数据范围，对应 RuoYi 的 `RoleDTO`。

    签发令牌时算一次存进会话，请求路径上按它解析数据权限（`modules/permission/data_scope.py`）。
    `data_scope` 留成原始的那一位字符而不是 `DataScope`：它要经过 JSON 存进会话再取回来，收窄
    成枚举的地方在解析那一步，认不出的值在那里炸掉。
    """

    role_id: int
    data_scope: str


def _view(role: Role) -> RoleView:
    return RoleView(
        id=role.id,
        role_name=role.role_name,
        role_key=role.role_key,
        role_sort=role.role_sort,
        data_scope=role.data_scope,
        menu_check_strictly=role.menu_check_strictly,
        dept_check_strictly=role.dept_check_strictly,
        status=role.status,
        remark=role.remark,
        created_at=role.created_at,
    )


def _apply(role: Role, draft: RoleDraft) -> Role:
    """把入参写到角色行上。新增和修改共用，漏字段的话两边会各漏各的。

    不碰 data_scope 和 dept_check_strictly：那两列由分配数据权限那条路单独改，跟着这里一起
    写的话，保存一次角色就把已经配好的数据范围重置回默认值了。
    """
    role.role_name = draft.role_name
    role.role_key = draft.role_key
    role.role_sort = draft.role_sort
    role.menu_check_strictly = draft.menu_check_strictly
    role.status = draft.status
    role.remark = draft.remark
    return role


class RoleService:
    """角色查询。别的模块拿到的就是这个类。"""

    def __init__(self, repository: RoleRepository, users: UserService, depts: DeptService) -> None:
        self._repository = repository
        self._users = users
        self._depts = depts

    async def menu_ids_of_user(self, user_id: int) -> list[int]:
        """这个人通过角色拿到了哪些菜单。没有角色、角色全被停用都给空列表。

        分两步查（先角色后菜单）而不是一条子查询：`sys_user_role` 属于 user 上下文，这一层
        不直接查它。两次都是走索引的小查询。
        """
        role_ids = await self._users.role_ids_of(user_id)
        return await self._repository.find_menu_ids(role_ids)

    async def menu_selection(self, role_id: int) -> RoleMenuSelection:
        """角色被授予的菜单，给菜单树回显用。角色不存在时抛 `RoleNotFound`。"""
        role = await self._require(role_id)

        return RoleMenuSelection(
            menu_ids=await self._repository.find_menu_ids([role_id]),
            check_strictly=role.menu_check_strictly,
        )

    async def dept_tree(self, role_id: int) -> RoleDeptTree:
        """分配数据权限的界面要的两样：整棵部门树 + 这个角色已经勾中的部门。

        树由部门模块算，勾中的那批也交给它筛：授权数据里存的是原始 id，指向的部门可能已经
        删掉了，父子节点关不关联显示还要看角色自己的 `dept_check_strictly`。
        """
        role = await self._require(role_id)
        checked = await self._depts.checked_ids(
            await self._repository.find_dept_ids(role_id), leaf_only=role.dept_check_strictly
        )
        return RoleDeptTree(checked_keys=checked, depts=await self._depts.tree(DeptCriteria()))

    async def menu_in_use(self, menu_id: int) -> bool:
        """有没有角色还绑着这个菜单。删菜单之前问一次。"""
        return await self._repository.exists_menu_binding(menu_id)

    async def unbind_menus(self, menu_ids: Collection[int]) -> None:
        """菜单被删掉时解除它们的角色绑定。

        **不提交**：调用它的是别的模块的删除用例，两次写要落在同一个事务里，否则菜单没了
        而绑定还在，下次建出同 id 的菜单会凭空带上一批授权。共用的是同一个会话，由那个用例
        提交。
        """
        await self._repository.delete_menu_bindings(menu_ids)

    async def list_roles(self, criteria: RoleCriteria, page: PageWindow) -> PageResult[RoleView]:
        """分页查角色。"""
        result = await self._repository.page(criteria, page)
        return result.map(_view)

    def iter_export_pages(
        self, criteria: RoleCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[RoleView]]:
        """按页交出导出数据，整张表不同时进内存。"""
        return iter_pages(lambda window: self.list_roles(criteria, window), size=size)

    async def options(self, role_ids: Collection[int] | None) -> list[RoleView]:
        """角色下拉框。只回没停用的，不传 id 就是全部。"""
        return [_view(role) for role in await self._repository.find_selectable(role_ids)]

    async def views_of(self, role_ids: Collection[int]) -> list[RoleView]:
        """按 id 取角色。停用的也回：这是回显某个人身上挂着什么，不是给他挑新的。

        挂着的停用角色在界面上凭空消失的话，操作者会以为那个人没有它。
        """
        return [_view(role) for role in await self._repository.find_by_ids(role_ids)]

    async def get(self, role_id: int) -> RoleView:
        """按 id 取一个角色，没有就抛 `RoleNotFound`，够不着就抛 `RoleDataScopeDenied`。

        对应 RuoYi `SysRoleController.getInfo` 里那句 `checkRoleDataScope`。
        """
        role = await self._require(role_id)
        await _ensure_visible(self._repository, role_id)
        return _view(role)

    async def ensure_assignable_to(self, role_ids: Collection[int], *, user_id: int | None) -> None:
        """这批角色能不能挂到这个人身上。user 模块建号和授权前走这里。

        `user_id` 为 None 表示还没有具体的人（新增用户），此时按普通账号算。

        超管角色只有超管本人能挂。RuoYi 是把它从提交的列表里静默剔掉，剔完为空才报错；这里
        直接拒：操作者在界面上勾了它、保存又提示成功，他没有任何办法知道那一项其实没生效。

        三道判断的顺序是超管、存在性、数据权限，最后一道分不出"不存在"和"看不见"，排在存在
        性之后才不会把打错的 id 报成没权限。
        """
        if not role_ids:
            return

        if SUPER_ADMIN_ROLE_ID in role_ids:
            if user_id is None or not await self._users.is_super_admin(user_id):
                raise SuperAdminRoleNotAssignable(SUPER_ADMIN_ROLE_ID)

        existing = await self._repository.find_existing_ids(role_ids)
        missing = [role_id for role_id in role_ids if role_id not in existing]
        if missing:
            raise RoleNotFound(missing[0])

        # 对应 RuoYi `insertUserRole` 里那句 selectRoleCount 校验：数据范围够不着的角色不能
        # 拿来授权，否则等于绕开数据权限把别人的角色发出去。
        visible = await self._repository.find_visible_ids(role_ids)
        denied = [role_id for role_id in role_ids if role_id not in visible]
        if denied:
            raise RoleDataScopeDenied(denied[0])

    async def keys_of_user(self, user_id: int) -> list[str]:
        """这个人拿到了哪些角色标识，判角色的接口和前端的 `hasRole` 用它。

        和 `menu_ids_of_user` 一样分两步查：`sys_user_role` 属于 user 上下文。

        超管必定带上超管角色标识，哪怕 `sys_user_role` 里一行都没给他挂。装完系统的初始
        状态就是这样，不补的话他连"必须是超管"的接口都进不去。
        """
        keys = await self._repository.find_keys(await self._users.role_ids_of(user_id))
        if await self._users.is_super_admin(user_id) and SUPER_ADMIN_ROLE_KEY not in keys:
            keys.insert(0, SUPER_ADMIN_ROLE_KEY)
        return keys

    async def data_scopes_of(self, user_id: int) -> list[RoleDataScope]:
        """这个人的角色各自配着什么数据范围，签发令牌时算一次存进会话。

        超管不在这里特判。他挂没挂角色都不受数据权限限制，判定按角色标识走
        （`keys_of_user` 已经保证标识里有超管那一条），在这里再补一个假角色只会让
        "他到底配了什么范围"变成两处说法。
        """
        return [
            RoleDataScope(role_id=role_id, data_scope=data_scope)
            for role_id, data_scope in await self._repository.find_data_scopes(
                await self._users.role_ids_of(user_id)
            )
        ]

    async def custom_dept_ids_of(self, role_id: int) -> list[int]:
        """角色的自定义数据权限勾中了哪些部门，对应 RuoYi 的 `sdss.getRoleCustom`。

        调用方是 `modules/permission/data_scope.py`，那边带 redis 缓存，失效点在
        `role/cache.py`。
        """
        return await self._repository.find_dept_ids(role_id)

    async def assignable_to(
        self, user_id: int | None, *, only_enabled: bool
    ) -> list[AssignableRole]:
        """建号 / 授权表单的角色候选，顺带标出这个人已经挂着哪几个。

        `user_id` 为 None 表示还没有具体的人（新增用户的表单），此时一个都不标。

        超管角色只对超管本人可见。留在候选里的话，一次保存就能把它挂到普通账号上，那个账号
        随即拿到全部权限——而这条接口本身只需要"能编辑用户"的权限。
        """
        target_is_super_admin = user_id is not None and await self._users.is_super_admin(user_id)
        assigned = set(await self._users.role_ids_of(user_id)) if user_id is not None else set()

        return [
            AssignableRole(role=_view(role), assigned=role.id in assigned)
            for role in await self._repository.find_assignable(only_enabled=only_enabled)
            if target_is_super_admin or role.id != SUPER_ADMIN_ROLE_ID
        ]

    async def _require(self, role_id: int) -> Role:
        role = await self._repository.find_by_id(role_id)
        if role is None:
            raise RoleNotFound(role_id)
        return role


class RoleAdminService:
    """角色管理的增删改和用户授权。一次调用一个事务。"""

    def __init__(
        self,
        session: AsyncSession,
        repository: RoleRepository,
        users: UserService,
        menus: MenuHierarchy,
        redis: PrefixedRedis,
    ) -> None:
        self._session = session
        self._repository = repository
        self._users = users
        self._menus = menus
        self._redis = redis

    async def _ensure_menu_tree_closed(self, menu_ids: Sequence[int]) -> None:
        """菜单授权必须连着上级目录一起给，漏了就拒掉整次保存。

        拦在写入这一刻，而不是查路由表时自动把上级补上：补了之后"界面上配的"和"实际生效的"
        就是两份，下次谁按界面显示的重新保存一遍又变回缺的那份，问题会周期性复发。

        前端那棵树提交的是勾中的加半勾中的，正常点界面出不了这个错。会踩到的是脚本、直接
        写 SQL、以及从别处导进来的授权数据。
        """
        missing = await self._menus.find_missing_ancestors(menu_ids)
        if missing:
            raise RoleMenuAncestorsMissing(missing)

    async def create(self, draft: RoleDraft) -> RoleView:
        """新增角色，连同它的菜单授权。"""
        _ensure_key_not_builtin(draft.role_key)
        await self._ensure_unique(draft, role_id=None)

        role = _apply(Role(), draft)
        role.data_scope = draft.data_scope
        role.dept_check_strictly = draft.dept_check_strictly
        await self._ensure_menu_tree_closed(draft.menu_ids)

        await self._repository.add(role)
        await self._repository.replace_menu_bindings(role.id, draft.menu_ids)

        await self._session.commit()
        # 回读一次才有 created_at：它是数据库的 CURRENT_TIMESTAMP，MySQL 又不支持
        # INSERT ... RETURNING，写完这一列在实例上仍是空的。不显式取，读它的时候会触发一次
        # 惰性加载，异步下直接抛 MissingGreenlet —— 而那时行已经提交了，客户端看到 500 但
        # 角色其实建成功了。
        await self._session.refresh(role)
        return _view(role)

    async def update(self, role_id: int, draft: RoleDraft) -> RoleView:
        """修改角色，菜单授权整体覆盖。"""
        role = await self._require_editable(role_id)
        if draft.role_key != role.role_key:
            # 内置角色的标识不能改走，别的角色也不能改成内置的那两个。
            _ensure_key_not_builtin(role.role_key)
            _ensure_key_not_builtin(draft.role_key)
        await self._ensure_unique(draft, role_id=role_id)
        if draft.status == Status.DISABLED:
            await self._ensure_can_disable(role)

        await self._ensure_menu_tree_closed(draft.menu_ids)

        _apply(role, draft)
        await self._repository.replace_menu_bindings(role_id, draft.menu_ids)

        await self._session.commit()
        return _view(role)

    async def set_data_scope(self, role_id: int, draft: DataScopeDraft) -> RoleView:
        """分配数据权限：改数据范围，并把自定义部门整体覆盖。"""
        role = await self._require_editable(role_id)

        role.data_scope = draft.data_scope
        role.dept_check_strictly = draft.dept_check_strictly
        await self._repository.replace_dept_bindings(role_id, draft.dept_ids)

        await self._session.commit()
        await invalidate_custom_depts_cache(self._redis, [role_id])
        return _view(role)

    async def change_status(self, role_id: int, status: Status) -> RoleView:
        """只改状态。停用之前要确认这个角色下没人挂着。"""
        role = await self._require_editable(role_id)
        if status == Status.DISABLED:
            await self._ensure_can_disable(role)

        role.status = status
        await self._session.commit()
        return _view(role)

    async def delete(self, role_ids: Sequence[int]) -> None:
        """软删一批角色，连它们的菜单和部门绑定一起清掉。有一条过不了就整批都不删。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的角色已经
        不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
        """
        roles = await self._repository.find_by_ids(role_ids)
        found = {role.id for role in roles}
        missing = [role_id for role_id in role_ids if role_id not in found]
        if missing:
            raise RoleNotFound(missing[0])

        # 先把整批都校验完再动手。边查边改的话，第 3 条不合格时前两条已经被标成删除，那两个
        # 实体留在会话里，下一条查询触发的 autoflush 就把它们写进去了。
        for role in roles:
            _ensure_not_super_admin(role.id)
            if await self._users.count_with_role(role.id) > 0:
                raise RoleAssignedToUser(role.id, role.role_name)
            await _ensure_visible(self._repository, role.id)

        for role in roles:
            role.mark_deleted()
        await self._repository.delete_bindings_of(found)
        await self._session.commit()
        await invalidate_custom_depts_cache(self._redis, found)

    async def assign_users(
        self, role_id: int, user_ids: Sequence[int], *, operator_id: int
    ) -> None:
        """把一批人挂到这个角色上。"""
        await self._require_editable(role_id)
        _ensure_not_self(user_ids, operator_id)
        await self._users.assign_role(role_id, user_ids)

    async def unassign_users(
        self, role_id: int, user_ids: Sequence[int], *, operator_id: int
    ) -> None:
        """把一批人从这个角色上摘下来。"""
        await self._require_editable(role_id)
        _ensure_not_self(user_ids, operator_id)
        await self._users.unassign_role(role_id, user_ids)

    async def _require_editable(self, role_id: int) -> Role:
        """取一个能改的角色行。超级管理员角色一律拦掉，够不着的角色也拦掉。

        改角色、分配数据权限、改状态、授权用户都从这里进，对应 RuoYi 在 `SysRoleController`
        那五个入口上逐个调的 `checkRoleDataScope`。
        """
        _ensure_not_super_admin(role_id)
        role = await self._repository.find_by_id(role_id)
        if role is None:
            raise RoleNotFound(role_id)
        # 排在存在性之后：`count_visible` 分不出"不存在"和"看不见"，先校验的话一个打错的 id
        # 会报成没权限。
        await _ensure_visible(self._repository, role_id)
        return role

    async def _ensure_unique(self, draft: RoleDraft, *, role_id: int | None) -> None:
        """新增和修改共用的两条查重。`role_id` 为 None 表示这是新增。"""
        if await self._repository.exists_name(role_name=draft.role_name, exclude_id=role_id):
            raise RoleNameDuplicated(draft.role_name)
        if await self._repository.exists_key(role_key=draft.role_key, exclude_id=role_id):
            raise RoleKeyDuplicated(draft.role_key)

    async def _ensure_can_disable(self, role: Role) -> None:
        """停用等于把这个角色的权限全收走，可挂着它的人还在。先把人摘下来再停用。"""
        if await self._users.count_with_role(role.id) > 0:
            raise RoleDisableRejected(role.id, role.role_name)


def _ensure_not_super_admin(role_id: int) -> None:
    if role_id == SUPER_ADMIN_ROLE_ID:
        raise SuperAdminRoleProtected(role_id)


async def _ensure_visible(repository: RoleRepository, role_id: int) -> None:
    """这个角色在不在当前账号的数据权限范围内，对应 RuoYi 的 `checkRoleDataScope`。

    写成模块级函数的理由和 user 那边一样：查询和管理两个 service 都要用它，而它们之间没有依赖
    关系。
    """
    if await repository.count_visible(role_id) == 0:
        raise RoleDataScopeDenied(role_id)


def _ensure_key_not_builtin(role_key: str) -> None:
    if role_key in BUILTIN_ROLE_KEYS:
        raise BuiltinRoleKeyReserved(role_key)


def _ensure_not_self(user_ids: Collection[int], operator_id: int) -> None:
    """不让操作者给自己加减角色：这次请求是靠改之前的权限放行的，改完他可能就进不来了。"""
    if operator_id in user_ids:
        raise SelfRoleChangeRejected(operator_id)

"""把角色配的数据范围解析成"能看见哪些部门、哪些人"。

对应 RuoYi 的 `ISysDataScopeService`（bean 名 `sdss`），外加 `PlusDataPermissionHandler` 里挑
模板、判超管那一段。解析结果放进 `core/data_scope.py` 的上下文，拼 SQL 条件的是
`infra/db/data_scope.py`。

RuoYi 在每条 SQL 编译时用 SpEL 惰性求值，本项目做不到：拼条件那段是同步代码，里面 await 不了。
改成请求入口解析一次（`modules/auth/dependencies.py` 的 `_enter_data_scope`）。代价被两件事按住 ——
角色和它们的数据范围来自会话不查库（RuoYi 的 `LoginUser.getRoles()` 同样是签发时的快照），
而超管、以及任意一个角色是"全部数据权限"时一条查询都不发。

和 `service.py` 一样只做汇总，自己不碰表也不碰缓存：部门子树问 dept，自定义授权部门问 role，
两份缓存各自完整地待在那两个模块的 `cache.py` 里（读写和失效都在那儿）。这里只管把六种范围翻译
成 `RoleScope`。
"""

from __future__ import annotations

from collections.abc import Sequence

from app.core.data_scope import RoleScope
from app.infra.redis import PrefixedRedis
from app.modules.dept.cache import cached_subtree_ids
from app.modules.dept.service import DeptService
from app.modules.role.cache import cached_custom_dept_ids
from app.modules.role.constants import DataScope
from app.modules.role.service import RoleDataScope, RoleService


class UnknownDataScope(Exception):
    """角色的数据范围不是那六个值之一。

    不登记进错误映射表：库里存着一个谁都解释不了的值，是数据坏了不是用户输入问题，500 加一条
    堆栈正是要的。放行会更糟——解释不了的范围被当成"不限"，等于静默地把数据权限关掉。
    """

    def __init__(self, role_id: int, data_scope: str) -> None:
        super().__init__(f"角色 {role_id} 的数据范围异常：{data_scope}")
        self.role_id = role_id
        self.data_scope = data_scope


class DataScopeService:
    """数据权限解析。auth 在解析令牌那一步调它，别的地方不用。"""

    def __init__(self, redis: PrefixedRedis, roles: RoleService, depts: DeptService) -> None:
        self._redis = redis
        self._roles = roles
        self._depts = depts

    async def resolve(
        self,
        *,
        user_id: int,
        dept_id: int | None,
        roles: Sequence[RoleDataScope],
        privileged: bool,
    ) -> tuple[RoleScope, ...] | None:
        """这次请求能看见哪些数据，返回 None 表示不受限。

        `privileged` 是超管或租户管理员，对应 RuoYi 的
        `LoginHelper.isSuperAdmin() || isTenantAdmin()`，判定用的角色标识在调用方手里。
        """
        if privileged:
            return None

        scopes: list[RoleScope] = []
        for role in roles:
            scope = await self._scope_of(role, user_id=user_id, dept_id=dept_id)
            # 有一个角色是"全部数据权限"，整条过滤就没了，剩下的角色不用再算。
            # RuoYi 在这里直接 return 空串。
            if scope is None:
                return None
            scopes.append(scope)

        if not scopes:
            # 一个角色都没挂的账号不受限制。这是 RuoYi 的行为：`buildDataFilter` 遍历完空的角色
            # 集合之后 conditions 是空的，返回空串等于放行。照抄了它。
            return None
        return tuple(scopes)

    async def _scope_of(
        self, role: RoleDataScope, *, user_id: int, dept_id: int | None
    ) -> RoleScope | None:
        """一个角色的可见范围，返回 None 表示这个角色不受限。"""
        match role.data_scope:
            case DataScope.ALL:
                return None
            case DataScope.CUSTOM:
                return RoleScope(dept_ids=await self._custom_depts(role.role_id))
            case DataScope.DEPARTMENT:
                # 没挂部门的账号一个部门都够不着。RuoYi 那边 `#user.deptId` 取到 null 时被
                # NullSafe 的求值上下文换成 -1，拼出来同样是条恒假的条件。
                return RoleScope(dept_ids=() if dept_id is None else (dept_id,))
            case DataScope.DEPARTMENT_AND_BELOW:
                return RoleScope(dept_ids=await self._dept_and_child(dept_id))
            case DataScope.SELF:
                return RoleScope(user_id=user_id)
            case DataScope.DEPARTMENT_AND_BELOW_OR_SELF:
                return RoleScope(dept_ids=await self._dept_and_child(dept_id), user_id=user_id)
            case _:
                raise UnknownDataScope(role.role_id, role.data_scope)

    async def _custom_depts(self, role_id: int) -> tuple[int, ...]:
        return tuple(await cached_custom_dept_ids(self._redis, self._roles, role_id))

    async def _dept_and_child(self, dept_id: int | None) -> tuple[int, ...]:
        # 没挂部门就没有子树可言，不用去问 dept 也不用占一个缓存 key
        if dept_id is None:
            return ()
        return tuple(await cached_subtree_ids(self._redis, self._depts, dept_id))

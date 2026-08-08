"""开通一家新租户：建部门、建管理员角色、建管理员账号、灌字典和参数。

单独一个文件，没有并进 `service.py`：这段编排要跨五个上下文，而 `service.py` 里别的用例一个
外部依赖都没有，混在一起会让"查一下租户能不能用"也拖上部门和角色的装配。

**整段跑在 `tenant_scope(新租户)` 里。** 各上下文的实现因此不用关心自己在给谁建数据，新行的
`tenant_id` 由 `infra/db/scoping.py` 按上下文自动填。切上下文只影响写进去的归属和查询补的
条件，操作人仍然是发起请求的那个超管，审计列记的也是他。

顺序不能动：部门要先有 id 才能把角色的数据范围绑上去，角色要先有 id 才能挂到账号上，账号建
完才知道部门负责人是谁。
"""

from __future__ import annotations

from collections.abc import Sequence

from app.core.tenant import tenant_scope
from app.modules.tenant.ports import (
    DeptProvisioning,
    RoleProvisioning,
    TenantDataSeeding,
    UserProvisioning,
)


class TenantProvisioner:
    """把一家新租户从空壳变成能登进去的状态。"""

    def __init__(
        self,
        depts: DeptProvisioning,
        roles: RoleProvisioning,
        users: UserProvisioning,
        dicts: TenantDataSeeding,
        configs: TenantDataSeeding,
        *,
        source_tenant_id: str,
    ) -> None:
        self._depts = depts
        self._roles = roles
        self._users = users
        self._dicts = dicts
        self._configs = configs
        # 字典和参数从哪家租户复制。默认租户里躺的是初始化脚本灌的那一套。
        self._source_tenant_id = source_tenant_id

    async def provision(
        self,
        *,
        tenant_id: str,
        company_name: str,
        menu_ids: Sequence[int],
        username: str,
        password: str,
    ) -> None:
        """开通 `tenant_id` 这家租户。不提交，事务由调用方那个用例划。

        部门名就是企业名：新租户的组织架构还没建，先给一个顶级部门让账号挂得上去。
        """
        with tenant_scope(tenant_id):
            dept_id = await self._depts.create_root_dept(company_name)
            role_id = await self._roles.create_tenant_admin(dept_id, menu_ids)
            user_id = await self._users.create_tenant_admin(
                dept_id=dept_id, role_id=role_id, username=username, password=password
            )
            # 建完账号才知道负责人是谁，所以部门要回过头来改一次。
            await self._depts.set_leader(dept_id, user_id)

        await self.seed_dicts([tenant_id])
        await self.seed_configs([tenant_id])

    async def seed_dicts(self, tenant_ids: Sequence[str]) -> set[str]:
        """把源租户的字典补进这些租户，已经有的不动，返回实际写过的租户编号。

        建租户和"同步租户字典"两条路走的是同一段代码：新租户什么都没有，补齐就等于全量复制。
        """
        return await self._dicts.copy_missing(
            source_tenant_id=self._source_tenant_id, target_tenant_ids=tenant_ids
        )

    async def seed_configs(self, tenant_ids: Sequence[str]) -> set[str]:
        """把源租户的参数配置补进这些租户，已经有的不动，返回实际写过的租户编号。"""
        return await self._configs.copy_missing(
            source_tenant_id=self._source_tenant_id, target_tenant_ids=tenant_ids
        )

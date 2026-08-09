"""写侧用例：租户的增删改，加三条同步接口。一次调用一个事务。"""

from __future__ import annotations

import secrets
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import DEFAULT_TENANT_ID, tenant_scope
from app.modules.tenant.constants import (
    MANAGEMENT_TENANT_PK,
    TENANT_ID_LENGTH,
    TENANT_ID_MAX_ATTEMPTS,
)
from app.modules.tenant.dto import TenantCreation, TenantDraft, TenantView
from app.modules.tenant.exceptions import (
    CompanyNameTaken,
    ManagementTenantProtected,
    TenantIdExhausted,
    TenantNotFound,
    TenantPackageNotFound,
    TenantRecordNotFound,
)
from app.modules.tenant.models import Tenant
from app.modules.tenant.ports import RoleProvisioning
from app.modules.tenant.provisioning import TenantProvisioner
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.shared.enums import Status


class TenantAdminService:
    """租户管理的增删改，加三条同步接口。一次调用一个事务。"""

    def __init__(
        self,
        session: AsyncSession,
        repository: TenantRepository,
        packages: TenantPackageRepository,
        provisioner: TenantProvisioner,
        roles: RoleProvisioning,
    ) -> None:
        self._session = session
        self._repository = repository
        self._packages = packages
        self._provisioner = provisioner
        self._roles = roles

    async def create(self, creation: TenantCreation) -> TenantView:
        """新增租户并把它开通到能登进去：建部门、管理员角色、管理员账号，灌字典和参数。

        整段在一个事务里。中途任何一步失败都回滚，不会留下一家建了一半、谁都进不去、又占着
        企业名称的租户。
        """
        draft = creation.draft
        await self._ensure_company_name_free(draft.company_name, exclude_id=None)
        menu_ids = await self._package_menu_ids(creation.package_id)

        row = draft.apply_to(Tenant())
        row.tenant_id = await self._generate_tenant_id()
        row.package_id = creation.package_id
        await self._repository.add(row)

        await self._provisioner.provision(
            tenant_id=row.tenant_id,
            company_name=draft.company_name,
            menu_ids=menu_ids,
            username=creation.username,
            password=creation.password,
        )

        await self._session.commit()
        # 回读一次才有 created_at：它是数据库的 CURRENT_TIMESTAMP，MySQL 又不支持
        # INSERT ... RETURNING，写完这一列在实例上仍是空的。不显式取，读它的时候会触发一次
        # 惰性加载，异步下直接抛 MissingGreenlet —— 而那时行已经提交了，客户端看到 500 但
        # 租户其实建成功了。
        await self._session.refresh(row)
        return TenantView.from_row(row)

    async def update(self, record_id: int, draft: TenantDraft) -> TenantView:
        """修改租户。租户编号和套餐不跟着改，理由见 `TenantDraft`。"""
        row = await self._require_editable(record_id)
        await self._ensure_company_name_free(draft.company_name, exclude_id=record_id)

        draft.apply_to(row)
        await self._session.commit()
        return TenantView.from_row(row)

    async def change_status(self, record_id: int, status: Status) -> TenantView:
        """只改状态。

        停用之后已经登进来的人不会立刻掉线：会话躺在 redis 里不再回查这张表，最长会多撑一个
        刷新令牌的有效期。真要立刻断掉得去强退在线会话。
        """
        row = await self._require_editable(record_id)

        row.status = status
        await self._session.commit()
        return TenantView.from_row(row)

    async def delete(self, record_ids: Sequence[int]) -> None:
        """软删一批租户。有一条过不了就整批都不删。

        租户行是软删，它名下的用户、部门、业务数据一行不动，还带着那个租户编号躺在库里。
        编号因此也不回收（`uq_sys_tenant_tenant_id` 把软删的行也算进去），复用会让新租户
        第一次查询就读到上一个租户的全部数据。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的租户
        已经不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
        """
        rows = await self._repository.find_by_ids(record_ids)
        found = {row.id for row in rows}
        missing = [record_id for record_id in record_ids if record_id not in found]
        if missing:
            raise TenantRecordNotFound(missing[0])

        # 先把整批都验一遍再动手。边验边改的话，管理租户排在后面时前面几家已经被标成删除了，
        # 靠的是会话没提交就关掉——那是兜底，不该是这条规则的依据。
        for row in rows:
            _ensure_not_management(row)
        for row in rows:
            row.mark_deleted()
        await self._session.commit()

    async def sync_package(self, tenant_id: str, package_id: int) -> None:
        """按套餐重算一家租户所有角色的菜单授权。

        管理员角色整体换成套餐里那批菜单；其余角色只做减法，套餐里没有的从它们身上摘掉。
        这条不对称是 RuoYi 的行为：套餐缩水时所有人都要跟着收窄，套餐扩容时只有管理员自动
        拿到新菜单，别的角色由管理员自己去分配。

        不改 `sys_tenant.package_id`。这条接口的语义是"套餐内容变了，把已经挂在这个套餐上的
        租户重算一遍"，换套餐是另一件事。
        """
        await self._require_tenant(tenant_id)
        menu_ids = await self._package_menu_ids(package_id)

        with tenant_scope(tenant_id):
            await self._roles.resync_package_menus(menu_ids)
        await self._session.commit()

    async def sync_dicts(self) -> None:
        """把默认租户的字典补进所有正常状态的租户，已经有的不动。

        新增字典项之后调它，让存量租户也拿到。默认租户自己是源，不在目标里。
        """
        await self._provisioner.seed_dicts(await self._sync_targets())
        await self._session.commit()

    async def sync_configs(self) -> None:
        """把默认租户的参数配置补进所有正常状态的租户，已经有的不动。"""
        await self._provisioner.seed_configs(await self._sync_targets())
        await self._session.commit()

    async def _sync_targets(self) -> list[str]:
        """同步往哪几家租户里写：状态正常的，排除掉作为源的默认租户。

        停用的租户不同步。它现在没人登得进去，等重新启用时再同步一次就够了，何况停用往往
        正是因为这家租户出了问题，不该继续往里写数据。
        """
        return [
            tenant_id
            for tenant_id in await self._repository.enabled_tenant_ids()
            if tenant_id != DEFAULT_TENANT_ID
        ]

    async def _package_menu_ids(self, package_id: int) -> list[int]:
        package = await self._packages.find_by_id(package_id)
        if package is None:
            raise TenantPackageNotFound(package_id)
        return package.menu_id_list

    async def _require_editable(self, record_id: int) -> Tenant:
        row = await self._repository.find_by_id(record_id)
        if row is None:
            raise TenantRecordNotFound(record_id)
        _ensure_not_management(row)
        return row

    async def _require_tenant(self, tenant_id: str) -> Tenant:
        row = await self._repository.find_by_tenant_id(tenant_id)
        if row is None:
            raise TenantNotFound(tenant_id)
        return row

    async def _ensure_company_name_free(self, company_name: str, *, exclude_id: int | None) -> None:
        """企业名称在租户之间唯一。

        不是数据库约束，是这条检查加一层唯一索引都没有的软约束——两个请求同时用同一个名字建
        租户会一起通过。撞上之后果是列表里出现两家同名企业，运维得自己去改一个，比把 500
        抛给用户轻。RuoYi 也只有这一道。
        """
        if await self._repository.exists_company_name(
            company_name=company_name, exclude_id=exclude_id
        ):
            raise CompanyNameTaken(company_name)

    async def _generate_tenant_id(self) -> str:
        """随机一个没被用过的六位数字编号。

        用 `secrets` 不是 `random`：这一串会出现在登录请求里，可预测的话，知道某家企业注册
        时间的人能猜出它的编号。

        撞上已用编号就重来，连着 `TENANT_ID_MAX_ATTEMPTS` 次都撞上直接抛错。一百万个取值里
        连撞十次说明租户数已经和取值空间同量级，再随机下去只会越来越慢。
        """
        used = await self._repository.all_tenant_ids()
        upper = 10**TENANT_ID_LENGTH
        for _ in range(TENANT_ID_MAX_ATTEMPTS):
            candidate = str(secrets.randbelow(upper)).zfill(TENANT_ID_LENGTH)
            if candidate not in used:
                return candidate
        raise TenantIdExhausted(TENANT_ID_MAX_ATTEMPTS)


def _ensure_not_management(tenant: Tenant) -> None:
    """管理租户不许改、不许停、不许删。

    它是超管所在的那一家，全平台的菜单和初始字典都躺在它名下。停用等于让所有人登不进后台，
    删掉连"再建一家租户"都做不了——建租户时的字典和参数正是从它那里复制的。

    编号和主键各挡一次：RuoYi 只按主键 1 判，而主键是自增的，从别处导数据进来时那一行未必
    还是 1；只按编号判则挡不住有人把默认租户的编号改掉再删。
    """
    if tenant.tenant_id == DEFAULT_TENANT_ID or tenant.id == MANAGEMENT_TENANT_PK:
        raise ManagementTenantProtected(tenant.tenant_id)

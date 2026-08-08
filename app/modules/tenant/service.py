"""租户模块的用例入口。外部模块只调这里的类，不碰 models.py 和 repository.py。

读和写分成三个类：

- `TenantService` —— 登录、注册、菜单树要问的那几件事，加租户管理页的查询。构造不需要会话
  之外的任何东西，所以 auth、user、menu 拿的是它。
- `TenantAdminService` —— 租户管理的增删改和三条同步接口，一次调用一个事务。它要拖上部门、
  角色、用户、字典、参数五个上下文，混进上面那个类会让登录的对象图跟着一起长。
- `DynamicTenantService` —— 超管把自己的数据视角切到别家租户。只碰 redis 和一次存在性校验。

规则本身在 `Tenant` 上，这几层只负责把行取出来、按顺序调用。
"""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow
from app.core.tenant import DEFAULT_TENANT_ID, tenant_scope
from app.modules.tenant.constants import (
    EXPORT_PAGE_SIZE,
    MANAGEMENT_TENANT_PK,
    TENANT_ID_LENGTH,
    TENANT_ID_MAX_ATTEMPTS,
    UNLIMITED_ACCOUNTS,
)
from app.modules.tenant.dynamic import DynamicTenantStore
from app.modules.tenant.exceptions import (
    CompanyNameTaken,
    ManagementTenantProtected,
    TenantIdExhausted,
    TenantNotFound,
    TenantPackageNotFound,
    TenantRecordNotFound,
)
from app.modules.tenant.listing import TenantCriteria
from app.modules.tenant.models import Tenant
from app.modules.tenant.ports import RoleProvisioning
from app.modules.tenant.provisioning import TenantProvisioner
from app.modules.tenant.repository import TenantRepository
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class TenantOption:
    """登录页下拉框里的一项：选哪家企业，登录时就带哪个 tenant_id。

    只有三个字段，联系人、过期时间这些不给出去——这是个不要凭据就能调的接口，
    多一个字段就是多一条能被匿名抓走的企业信息。
    """

    tenant_id: str
    company_name: str
    domain: str


@dataclass(frozen=True, slots=True)
class TenantChoices:
    """登录页要的全部内容：还没登录的人也拿得到。

    `enabled` 为 False 时 `options` 一定是空的，前端据此不显示下拉框，登录请求走默认租户。
    """

    enabled: bool
    options: list[TenantOption]


@dataclass(frozen=True, slots=True)
class PackageMenuSelection:
    """一个租户套餐包含的菜单，以及前端菜单树该怎么勾。"""

    menu_ids: list[int]
    # 勾选父节点时是否连带子节点。为真时前端只认末级节点，父节点由它自己按子节点算出来。
    check_strictly: bool


@dataclass(frozen=True, slots=True)
class TenantView:
    """一个租户的对外视图，租户管理页的列表、详情和导出都用它。"""

    id: int
    tenant_id: str
    contact_user_name: str | None
    contact_phone: str | None
    company_name: str | None
    license_number: str | None
    address: str | None
    intro: str | None
    domain: str | None
    remark: str | None
    package_id: int | None
    expire_time: datetime | None
    account_count: int
    status: str
    created_at: datetime | None


@dataclass(frozen=True, slots=True)
class TenantDraft:
    """修改租户时能改的那些字段。

    没有 `tenant_id` 和 `package_id`：编号一辈子不变，套餐改了要走
    `TenantAdminService.sync_package`，那件事得连角色的菜单授权一起重算，不是改一列就完了。
    """

    contact_user_name: str
    contact_phone: str
    company_name: str
    license_number: str | None = None
    address: str | None = None
    intro: str | None = None
    domain: str | None = None
    remark: str | None = None
    expire_time: datetime | None = None
    account_count: int = UNLIMITED_ACCOUNTS
    status: Status = Status.NORMAL


@dataclass(frozen=True, slots=True)
class TenantCreation:
    """新增租户的入参：租户本身，加上开通时那个管理员账号。

    账号和密码只在这里出现，建完就落进 `sys_user`，租户表不存它们。
    """

    draft: TenantDraft
    package_id: int
    username: str
    password: str


def _option(tenant: Tenant) -> TenantOption:
    # 企业名和域名都可空，给空串而不是 null：前端拿它直接显示和比较，少一层判空。
    return TenantOption(
        tenant_id=tenant.tenant_id,
        company_name=tenant.company_name or "",
        domain=tenant.domain or "",
    )


def _view(tenant: Tenant) -> TenantView:
    return TenantView(
        id=tenant.id,
        tenant_id=tenant.tenant_id,
        contact_user_name=tenant.contact_user_name,
        contact_phone=tenant.contact_phone,
        company_name=tenant.company_name,
        license_number=tenant.license_number,
        address=tenant.address,
        intro=tenant.intro,
        domain=tenant.domain,
        remark=tenant.remark,
        package_id=tenant.package_id,
        expire_time=tenant.expire_time,
        account_count=tenant.account_count,
        status=tenant.status,
        created_at=tenant.created_at,
    )


def _apply(tenant: Tenant, draft: TenantDraft) -> Tenant:
    """把入参写到租户行上。新增和修改共用，漏字段的话两边会各漏各的。

    不碰 tenant_id 和 package_id，理由见 `TenantDraft`。
    """
    tenant.contact_user_name = draft.contact_user_name
    tenant.contact_phone = draft.contact_phone
    tenant.company_name = draft.company_name
    tenant.license_number = draft.license_number
    tenant.address = draft.address
    tenant.intro = draft.intro
    tenant.domain = draft.domain
    tenant.remark = draft.remark
    tenant.expire_time = draft.expire_time
    tenant.account_count = draft.account_count
    tenant.status = draft.status
    return tenant


class TenantService:
    def __init__(self, repository: TenantRepository, *, enabled: bool) -> None:
        self._repository = repository
        self._enabled = enabled

    async def ensure_usable(self, tenant_id: str) -> None:
        """租户存在、没停用、没过期。登录和续签令牌都要过这一道。

        放在校验账号密码之前：租户停掉之后，它名下的人应该看到"租户已停用"，
        而不是一个账号一个账号地试出密码是对的、但进不去。
        """
        tenant = await self._require(tenant_id)
        tenant.ensure_usable()

    async def ensure_can_accept_new_user(self, tenant_id: str, current_user_count: int) -> None:
        """还能不能往这个租户里加人：租户存在、没停用、没过期，且没到人数上限。

        人数由调用方数好传进来。用户表属于 user 上下文，这一层不查它。

        并发下两个请求会拿到同一个 current_user_count 一起通过，人数可能超出上限一两个。
        要严格卡住得锁住租户行，代价是每次建用户都串行化。
        """
        tenant = await self._require(tenant_id)
        tenant.ensure_usable()
        tenant.ensure_can_add_account(current_user_count)

    async def list_choices(self, *, host: str | None, unrestricted: bool) -> TenantChoices:
        """登录页的租户下拉框：这个域名下能选哪几家企业。

        `host` 是请求打在哪个域名上，由调用方从请求里取好传进来。`unrestricted` 为 True 时
        不按域名筛——超管要在任何域名下都看得到全部租户，否则他连别家的后台都进不去。

        域名一条都匹配不上时回全量，而不是空列表：多数部署根本不给租户配域名，按空列表返回
        的话下拉框是空的，谁都登不进去。

        停用和过期的租户也在列表里。选中它们的人会在登录时拿到"租户已停用/已过期"，比下拉框
        里凭空少一家、让人以为是自己记错了公司名要好排查。
        """
        if not self._enabled:
            return TenantChoices(enabled=False, options=[])

        options = [_option(tenant) for tenant in await self._repository.list_all()]
        if unrestricted:
            return TenantChoices(enabled=True, options=options)

        matched = [
            option
            for option in options
            if host is not None and option.domain.casefold() == host.casefold()
        ]
        return TenantChoices(enabled=True, options=matched or options)

    async def package_menu_selection(self, package_id: int) -> PackageMenuSelection:
        """套餐里配了哪些菜单，给菜单树回显用。套餐不存在时抛 `TenantPackageNotFound`。

        菜单 id 是逗号分隔存在一列里的，解析在 `TenantPackage` 上，这一层只把行取出来。
        """
        package = await self._repository.find_package_by_id(package_id)
        if package is None:
            raise TenantPackageNotFound(package_id)

        return PackageMenuSelection(
            menu_ids=package.menu_id_list,
            check_strictly=package.menu_check_strictly,
        )

    async def list_tenants(
        self, criteria: TenantCriteria, page: PageWindow
    ) -> PageResult[TenantView]:
        """分页查租户。"""
        result = await self._repository.page(criteria, page)
        return result.map(_view)

    async def iter_export_pages(
        self, criteria: TenantCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[TenantView]]:
        """按页交出导出数据，整张表不同时进内存。

        用 offset 翻页，所以导出期间有人新增或删除租户时，页边界上可能重复或漏掉一行。换成
        按 id 游标能避免，但那样就不支持按任意列排序了，而导出要跟着列表页的排序走。
        """
        current = 1
        while True:
            result = await self.list_tenants(criteria, PageWindow(current, size))
            if not result.records:
                return
            yield result.records
            if current * size >= result.total:
                return
            current += 1

    async def get(self, record_id: int) -> TenantView:
        """按主键取一个租户，没有就抛 `TenantRecordNotFound`。"""
        return _view(await self._require_record(record_id))

    async def _require(self, tenant_id: str) -> Tenant:
        tenant = await self._repository.find_by_tenant_id(tenant_id)
        if tenant is None:
            raise TenantNotFound(tenant_id)
        return tenant

    async def _require_record(self, record_id: int) -> Tenant:
        tenant = await self._repository.find_by_id(record_id)
        if tenant is None:
            raise TenantRecordNotFound(record_id)
        return tenant


class TenantAdminService:
    """租户管理的增删改，加三条同步接口。一次调用一个事务。"""

    def __init__(
        self,
        session: AsyncSession,
        repository: TenantRepository,
        provisioner: TenantProvisioner,
        roles: RoleProvisioning,
    ) -> None:
        self._session = session
        self._repository = repository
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

        row = _apply(Tenant(), draft)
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
        return _view(row)

    async def update(self, record_id: int, draft: TenantDraft) -> TenantView:
        """修改租户。租户编号和套餐不跟着改，理由见 `TenantDraft`。"""
        row = await self._require_editable(record_id)
        await self._ensure_company_name_free(draft.company_name, exclude_id=record_id)

        _apply(row, draft)
        await self._session.commit()
        return _view(row)

    async def change_status(self, record_id: int, status: Status) -> TenantView:
        """只改状态。

        停用之后已经登进来的人不会立刻掉线：会话躺在 redis 里不再回查这张表，最长会多撑一个
        刷新令牌的有效期。真要立刻断掉得去强退在线会话。
        """
        row = await self._require_editable(record_id)

        row.status = status
        await self._session.commit()
        return _view(row)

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
        package = await self._repository.find_package_by_id(package_id)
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


class DynamicTenantService:
    """把超管的数据视角临时切到别家租户，以及切回来。

    切换只影响这个人后续请求看到的数据，不改他的会话和权限：他仍然是超管，只是查询补的
    租户条件和 redis key 的租户段换成了目标租户。
    """

    def __init__(
        self, repository: TenantRepository, store: DynamicTenantStore, *, enabled: bool
    ) -> None:
        self._repository = repository
        self._store = store
        self._enabled = enabled

    async def switch(self, user_id: int, tenant_id: str) -> None:
        """把这个人切到目标租户。租户不存在时抛 `TenantNotFound`。

        存在性在这里就查掉，RuoYi 没有这道检查。少了它，切到一个打错的编号之后每个页面都是
        空的，而界面上没有任何东西说明原因，只会被当成数据丢了。

        停用和过期的租户可以切进去：超管切过去往往正是为了处理它为什么停用。
        """
        if not self._enabled:
            return
        if await self._repository.find_by_tenant_id(tenant_id) is None:
            raise TenantNotFound(tenant_id)
        await self._store.set(user_id, tenant_id)

    async def clear(self, user_id: int) -> None:
        """切回自己的租户。没切过也照常成功，这条接口是幂等的。"""
        if not self._enabled:
            return
        await self._store.clear(user_id)

    async def effective_tenant_id(self, *, user_id: int, session_tenant_id: str) -> str:
        """这次请求实际该用哪个租户：切过就是切到的那家，没切过就是会话里的那家。

        每个已登录请求都会调它，单租户部署下直接返回，一次 redis 都不查。

        目标租户在切过去之后被删掉的话，这里照样返回它，所有查询都会是空的。每个请求回查一次
        库能挡住，代价是给所有请求加一次点查，而这是个只有超管在排查问题时才用的功能。
        """
        if not self._enabled:
            return session_tenant_id
        return await self._store.get(user_id) or session_tenant_id


def _ensure_not_management(tenant: Tenant) -> None:
    """管理租户不许改、不许停、不许删。

    它是超管所在的那一家，全平台的菜单和初始字典都躺在它名下。停用等于让所有人登不进后台，
    删掉连"再建一家租户"都做不了——建租户时的字典和参数正是从它那里复制的。

    编号和主键各挡一次：RuoYi 只按主键 1 判，而主键是自增的，从别处导数据进来时那一行未必
    还是 1；只按编号判则挡不住有人把默认租户的编号改掉再删。
    """
    if tenant.tenant_id == DEFAULT_TENANT_ID or tenant.id == MANAGEMENT_TENANT_PK:
        raise ManagementTenantProtected(tenant.tenant_id)

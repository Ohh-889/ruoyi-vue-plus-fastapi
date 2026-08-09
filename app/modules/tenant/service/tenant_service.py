"""读侧用例：别的模块问租户什么，以及租户管理页的查询。

这个类构造只要一个会话，所以 auth、user、menu 拿的是它。写侧在
`tenant_admin_service.py`，那边要拖上五个上下文。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from app.core.pagination import PageResult, PageWindow
from app.modules.tenant.constants import EXPORT_PAGE_SIZE
from app.modules.tenant.dto import (
    PackageMenuSelection,
    TenantChoices,
    TenantOption,
    TenantView,
)
from app.modules.tenant.exceptions import (
    TenantNotFound,
    TenantPackageNotFound,
    TenantRecordNotFound,
)
from app.modules.tenant.listing import TenantCriteria
from app.modules.tenant.models import Tenant
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository


class TenantService:
    def __init__(
        self,
        repository: TenantRepository,
        packages: TenantPackageRepository,
        *,
        enabled: bool,
    ) -> None:
        self._repository = repository
        self._packages = packages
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

        options = [TenantOption.from_row(tenant) for tenant in await self._repository.list_all()]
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
        package = await self._packages.find_by_id(package_id)
        if package is None:
            raise TenantPackageNotFound(package_id)
        return PackageMenuSelection.from_row(package)

    async def list_tenants(
        self, criteria: TenantCriteria, page: PageWindow
    ) -> PageResult[TenantView]:
        """分页查租户。"""
        result = await self._repository.page(criteria, page)
        return result.map(TenantView.from_row)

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
        return TenantView.from_row(await self._require_record(record_id))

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

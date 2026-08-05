"""租户模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

规则本身在 `Tenant` 上，这一层只负责把行取出来、按顺序调用。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.tenant.exceptions import TenantNotFound, TenantPackageNotFound
from app.modules.tenant.models import Tenant
from app.modules.tenant.repository import TenantRepository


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


def _option(tenant: Tenant) -> TenantOption:
    # 企业名和域名都可空，给空串而不是 null：前端拿它直接显示和比较，少一层判空。
    return TenantOption(
        tenant_id=tenant.tenant_id,
        company_name=tenant.company_name or "",
        domain=tenant.domain or "",
    )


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

    async def _require(self, tenant_id: str) -> Tenant:
        tenant = await self._repository.find_by_tenant_id(tenant_id)
        if tenant is None:
            raise TenantNotFound(tenant_id)
        return tenant

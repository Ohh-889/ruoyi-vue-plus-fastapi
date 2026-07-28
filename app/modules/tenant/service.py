"""租户模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

规则本身在 `Tenant` 上，这一层只负责把行取出来、按顺序调用。
"""

from __future__ import annotations

from app.modules.tenant.exceptions import TenantNotFound
from app.modules.tenant.models import Tenant
from app.modules.tenant.repository import TenantRepository


class TenantService:
    def __init__(self, repository: TenantRepository) -> None:
        self._repository = repository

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

    async def _require(self, tenant_id: str) -> Tenant:
        tenant = await self._repository.find_by_tenant_id(tenant_id)
        if tenant is None:
            raise TenantNotFound(tenant_id)
        return tenant

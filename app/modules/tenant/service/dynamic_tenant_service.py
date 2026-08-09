"""动态租户：超管把自己的数据视角临时切到别家租户，以及切回来。"""

from __future__ import annotations

from app.modules.tenant.dynamic import DynamicTenantStore
from app.modules.tenant.exceptions import TenantNotFound
from app.modules.tenant.repository import TenantRepository


class DynamicTenantService:
    """切换只影响这个人后续请求看到的数据，不改他的会话和权限：他仍然是超管，只是查询补的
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

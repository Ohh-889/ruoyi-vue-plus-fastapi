"""动态租户：超管把自己的数据视角临时切到别家租户。

存 redis 而不是请求上下文，因为它要跨请求活着——切过去之后接着操作的是后面每一个请求，
落在进程内存里的话，多副本部署下切换只对其中一台生效。

**key 必须走 `global:` 命名空间。** redis 客户端开了 `tenant_aware` 之后普通 key 会带上当前
租户段，而这个 key 恰恰是在"当前租户是谁"定下来之前读的，写它的时候上下文是超管自己的租户、
清它的时候上下文已经是切过去的那家，跟着租户走就会清不掉——人再也回不到自己的租户。

不设过期时间，和 RuoYi 一致：切过去是为了长时间排查一家租户的数据，中途过期会让人以为数据
被改了。代价是忘记清理的话这个视角一直挂着，见 README 的已知缺口。
"""

from __future__ import annotations

from app.infra.redis import PrefixedRedis
from app.infra.redis.decoding import as_str

# 对齐 RuoYi 的 GlobalConstants.GLOBAL_REDIS_KEY + "dynamicTenant"。
_KEY_TEMPLATE = "global:dynamicTenant:{user_id}"


class DynamicTenantStore:
    """谁把自己切到了哪家租户。一个人最多有一个。"""

    def __init__(self, redis: PrefixedRedis) -> None:
        self._redis = redis

    async def get(self, user_id: int) -> str | None:
        return as_str(await self._redis.get(_KEY_TEMPLATE.format(user_id=user_id)))

    async def set(self, user_id: int, tenant_id: str) -> None:
        await self._redis.set(_KEY_TEMPLATE.format(user_id=user_id), tenant_id)

    async def clear(self, user_id: int) -> None:
        await self._redis.delete(_KEY_TEMPLATE.format(user_id=user_id))

"""令牌的存取。key 的拼法和过期时长只出现在这个文件里。

放 redis 不放进程内存：多节点部署时签发和校验多半落在不同节点上，而且重启不该把所有人
踢下线。过期交给 redis，不需要清理任务。
"""

from __future__ import annotations

from datetime import timedelta

from app.infra.redis import PrefixedRedis
from app.modules.auth.constants import KEY_NAMESPACE
from app.modules.auth.session import AuthSession, RefreshRecord


class TokenRepository:
    def __init__(
        self, redis: PrefixedRedis, *, refresh_ttl: timedelta, access_ttl: timedelta
    ) -> None:
        self._redis = redis
        self._refresh_ttl = refresh_ttl
        self._access_ttl = access_ttl

    @property
    def refresh_ttl(self) -> timedelta:
        """刷新令牌能活多久。登录响应要把它告诉客户端，所以得读得出来。

        暴露出去而不是让用例自己也配一份，是为了让它只有一个值：两处各读一次配置的话，
        改了其中一处，响应里报的有效期就和 key 真正的过期时间对不上，而且不会有人发现。
        """
        return self._refresh_ttl

    async def save(
        self,
        *,
        access_digest: str,
        session: AuthSession,
        refresh_digest: str,
        record: RefreshRecord,
    ) -> None:
        """写一对令牌。

        访问令牌的 key 按刷新令牌的时长过期，不按它自己那个短得多的有效期。到期就消失的话，
        "令牌过期了"和"这张令牌根本没存在过"在读的时候完全一样，而前端要按这两种分岔：过期
        去续签（9999），不认识就跳登录页（8888）。所以真正的过期时间写在值里
        （`AuthSession.expires_at`），key 的 TTL 只负责兜底回收。

        先写刷新令牌再写访问令牌。反过来的话，中间失败会留下一张能用、但永远续不了签的
        访问令牌，用户在有效期内一切正常，过期的那一刻被静默踢出去。
        """
        await self._redis.set_json(self._refresh_key(refresh_digest), record, ex=self._refresh_ttl)
        await self._redis.set_json(self._access_key(access_digest), session, ex=self._refresh_ttl)

    async def load(self, access_digest: str) -> AuthSession | None:
        """读访问令牌背后的会话，不存在返回 None。每个需要登录的请求都会走这里。"""
        return await self._redis.get_model(self._access_key(access_digest), AuthSession)

    async def take(self, access_digest: str) -> AuthSession | None:
        """取出访问令牌背后的会话并同时作废。登出用。"""
        raw = await self._redis.getdel(self._access_key(access_digest))
        return AuthSession.model_validate_json(raw) if raw is not None else None

    async def take_refresh(self, refresh_digest: str) -> RefreshRecord | None:
        """取出刷新令牌的记录并同时作废，不存在返回 None。

        用 GETDEL 一条命令做，一张刷新令牌因此只能用一次。写成 GET + DEL 两条时，两个并发
        的续签请求会双双在对方 DEL 之前读到记录，一张刷新令牌换出两对令牌。
        """
        raw = await self._redis.getdel(self._refresh_key(refresh_digest))
        return RefreshRecord.model_validate_json(raw) if raw is not None else None

    async def rotate_access(self, access_digest: str) -> None:
        """作废访问令牌，并留个墓碑说明它是被续签换掉的，不是登出作废的。

        不留墓碑的话两者都只是"查不到"，而它们对客户端意义相反：被换掉了，拿新令牌重连就行；
        被登出了，必须重新登录。墓碑只需要活到这张令牌本来的寿命为止——过了那个点，它就算
        还在也已经是过期令牌了。
        """
        await self._redis.delete(self._access_key(access_digest))
        await self._redis.set(self._rotated_key(access_digest), "1", ex=self._access_ttl)

    async def was_rotated(self, access_digest: str) -> bool:
        """这张访问令牌是不是被续签换掉的。只在 load 已经落空之后问，正常请求不会走到。"""
        return bool(await self._redis.exists(self._rotated_key(access_digest)))

    async def delete_refresh(self, refresh_digest: str) -> None:
        await self._redis.delete(self._refresh_key(refresh_digest))

    def _access_key(self, token_digest: str) -> str:
        return f"{KEY_NAMESPACE}:token:{token_digest}"

    def _refresh_key(self, token_digest: str) -> str:
        return f"{KEY_NAMESPACE}:refresh:{token_digest}"

    def _rotated_key(self, token_digest: str) -> str:
        return f"{KEY_NAMESPACE}:rotated:{token_digest}"

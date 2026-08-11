"""答案的存取。key 的拼法和有效期只出现在这个文件里。

答案放 redis 而不是进程内存，多节点部署时出题和验答案很可能落在不同节点上。
过期也交给 redis，不需要清理任务。
"""

from __future__ import annotations

from datetime import timedelta

from app.infra.redis import PrefixedRedis
from app.infra.redis.decoding import as_str
from app.modules.captcha.constants import KEY_NAMESPACE


class CaptchaRepository:
    def __init__(self, redis: PrefixedRedis, *, ttl: timedelta) -> None:
        self._redis = redis
        self._ttl = ttl

    async def save(self, challenge_id: str, code: str) -> None:
        await self._redis.set(self._key(challenge_id), code, ex=self._ttl)

    async def take(self, challenge_id: str) -> str | None:
        """取出答案并同时作废，不存在或已过期返回 None。

        用 GETDEL 一条命令做。写成 GET + DEL 两条时，两个请求同时提交同一个
        challenge_id 会双双在对方 DEL 之前读到答案，一张验证码被用两次。
        GETDEL 需要 redis 6.2+，服务端更老要改成 Lua 脚本。
        """
        return as_str(await self._redis.getdel(self._key(challenge_id)))

    def _key(self, challenge_id: str) -> str:
        return f"{KEY_NAMESPACE}:{challenge_id}"

"""验证码和重发冷却的存取。key 的拼法和有效期只出现在这个文件里。

答案放 redis 而不是进程内存：发码和验码很可能落在不同节点上。过期交给 redis，不需要
清理任务。
"""

from __future__ import annotations

from datetime import timedelta

from app.infra.redis import PrefixedRedis
from app.modules.emailcode.constants import COOLDOWN_NAMESPACE, KEY_NAMESPACE


class EmailCodeRepository:
    def __init__(self, redis: PrefixedRedis, *, ttl: timedelta, resend_interval: timedelta) -> None:
        self._redis = redis
        self._ttl = ttl
        self._resend_interval = resend_interval

    async def start_cooldown(self, email: str) -> bool:
        """占住这个邮箱的冷却位，占到了返回 True。

        SET NX 一条命令做完判断和占位。写成"先查有没有、再设置"的话，同一秒里点两次
        发送按钮的两个请求会双双查到没有，各发一封信。
        """
        acquired = await self._redis.set(
            self._cooldown_key(email), "1", ex=self._resend_interval, nx=True
        )
        return bool(acquired)

    async def save(self, email: str, code: str) -> None:
        await self._redis.set(self._key(email), code, ex=self._ttl)

    async def take(self, email: str) -> str | None:
        """取出答案并同时作废，不存在或已过期返回 None。

        用 GETDEL 一条命令做，理由同 captcha：写成 GET + DEL 时，两个并发请求会在对方
        DEL 之前双双读到答案，一个码被用两次。
        """
        return await self._redis.getdel(self._key(email))

    def _key(self, email: str) -> str:
        return f"{KEY_NAMESPACE}:{email}"

    def _cooldown_key(self, email: str) -> str:
        return f"{COOLDOWN_NAMESPACE}:{email}"

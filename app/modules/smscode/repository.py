"""验证码和重发冷却的存取。key 的拼法和有效期只出现在这个文件里。

答案放 redis 而不是进程内存：发码和验码很可能落在不同节点上。过期交给 redis，不需要
清理任务。
"""

from __future__ import annotations

from datetime import timedelta

from app.infra.redis import PrefixedRedis
from app.modules.smscode.constants import COOLDOWN_NAMESPACE, KEY_NAMESPACE


class SmsCodeRepository:
    def __init__(self, redis: PrefixedRedis, *, ttl: timedelta, resend_interval: timedelta) -> None:
        self._redis = redis
        self._ttl = ttl
        self._resend_interval = resend_interval

    async def start_cooldown(self, phone: str) -> bool:
        """占住这个号码的冷却位，占到了返回 True。

        SET NX 一条命令做完判断和占位。写成"先查有没有、再设置"的话，同一秒里点两次
        发送按钮的两个请求会双双查到没有，各发一条短信。
        """
        acquired = await self._redis.set(
            self._cooldown_key(phone), "1", ex=self._resend_interval, nx=True
        )
        return bool(acquired)

    async def save(self, phone: str, code: str) -> None:
        await self._redis.set(self._key(phone), code, ex=self._ttl)

    async def peek(self, phone: str) -> str | None:
        """读出答案但不作废，不存在或已过期返回 None。

        不在这里删是为了让答错的人能接着重输：删掉的话，手滑输错一个数字就得重新发一条
        短信，而重发还卡着冷却。防暴力猜码交给 `LoginLockout`（错几次锁多久是它的事）。
        """
        return await self._redis.get(self._key(phone))

    async def consume(self, phone: str) -> bool:
        """作废这个码，删到了返回 True。

        答对之后才调，返回值就是"这次是不是我第一个用掉它的"：两个并发请求会双双 peek
        到同一个答案，谁的 DEL 删到那个 key 谁才算数，另一个拿到 False 当失效处理。
        一次性因此不靠 GETDEL 也成立。
        """
        return bool(await self._redis.delete(self._key(phone)))

    def _key(self, phone: str) -> str:
        return f"{KEY_NAMESPACE}:{phone}"

    def _cooldown_key(self, phone: str) -> str:
        return f"{COOLDOWN_NAMESPACE}:{phone}"

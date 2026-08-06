"""连续输错就锁一段时间。对应 RuoYi 的 `SysLoginService.checkLogin()`。

计数放 redis，key 是"租户 + 这次登录填的那个身份"（账号名 / 邮箱）。RuoYi 只用账号名，
多租户下两个租户的同名账号会共用一个计数器，这里补上租户。

**只有校验凭据那一步失败才计数。** 验证码错、客户端没登记、租户停用都不算：那些不需要知道
密码就能触发，算进去等于给了任何人一个锁死别人账号的开关。哪一步算"校验凭据"由各个策略用
`guard()` 圈出来 —— 只有它知道自己是在比密码还是在比验证码。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from app.core.exceptions import resolve_error_mapping
from app.infra.redis import PrefixedRedis
from app.infra.redis.counter import incr_with_ttl
from app.modules.auth.constants import LOCKOUT_KEY_NAMESPACE
from app.modules.auth.exceptions import AccountLocked


class LoginLockout:
    def __init__(self, redis: PrefixedRedis, *, max_attempts: int, lock_ttl: timedelta) -> None:
        self._redis = redis
        self._max_attempts = max_attempts
        self._lock_ttl = lock_ttl
        self._lock_minutes = max(1, int(lock_ttl.total_seconds() // 60))

    @asynccontextmanager
    async def guard(self, tenant_id: str, identity: str) -> AsyncIterator[None]:
        """圈住"校验凭据"那一步：进来先看锁没锁，里面抛异常就记一次，正常出来就清零。

        圈得越小越好。里面放的东西越多，越容易把"和凭据无关的故障"算成一次输错 ——
        比如查库超时。TTL 兜着底，最坏情况是用户白等一个锁定周期。
        """
        await self._ensure_not_locked(tenant_id, identity)
        try:
            yield
        except Exception as exc:
            await self._register_failure(tenant_id, identity, exc)
            raise
        await self._reset(tenant_id, identity)

    async def unlock(self, tenant_id: str, identity: str) -> bool:
        """管理员手工解锁：把这个身份的失败计数抹掉，返回原来锁没锁着。

        对应 RuoYi `SysLogininforController.unlock`。它只按账号名解锁，这里的 identity 是
        "这次登录填的那个串"，账号名、邮箱、手机号都能传 —— 三种登录方式各按自己的身份计数
        （见 `guard` 的调用方），只认账号名的话另外两种锁上了就没有解法。

        没锁着也照常删、照常回成功：解锁要的是"这个人现在能登录"，不是"我刚才确实解开了一
        把锁"。为一个已经自己过期的计数器报错，只会让管理员以为解锁失败。
        """
        removed = await self._redis.delete(self._key(tenant_id, identity))
        return bool(removed)

    async def _ensure_not_locked(self, tenant_id: str, identity: str) -> None:
        failures = await self._redis.get(self._key(tenant_id, identity))
        if failures is not None and int(failures) >= self._max_attempts:
            raise AccountLocked(identity, self._lock_minutes)

    async def _register_failure(self, tenant_id: str, identity: str, failed: Exception) -> None:
        """次数加一，并把锁定窗口往后推。

        每次失败都重设 TTL，所以"最后一次错误之后安静满 lockTime"才解锁，而不是"第一次错误
        之后满 lockTime"。后者会让攻击者卡着窗口边缘一直试下去。RuoYi 也是每次重设。

        计数和续期走同一条命令：分两条发的话，进程在中间挂掉就留下一个没有 TTL 的计数器，
        那个账号会被永久锁死，只能人工进 redis 删 key。

        达到上限时立刻抛，不等下一次请求：让攻击者用完最后一次机会还得到一个"密码错误"的
        回答，等于白送一次试探。
        """
        failures = await incr_with_ttl(
            self._key(tenant_id, identity),
            ttl=self._lock_ttl,
            renew=True,
            client=self._redis,
        )
        if failures >= self._max_attempts:
            raise AccountLocked(identity, self._lock_minutes)

        _warn_remaining(failed, self._max_attempts - failures)

    async def _reset(self, tenant_id: str, identity: str) -> None:
        """登录成功就清零。不清的话，一个每天都会输错一两次的人迟早会被自己锁住。"""
        await self._redis.delete(self._key(tenant_id, identity))

    def _key(self, tenant_id: str, identity: str) -> str:
        return f"{LOCKOUT_KEY_NAMESPACE}:{tenant_id}:{identity}"


def _warn_remaining(failed: Exception, remaining: int) -> None:
    """在原来那句错误后面接上"还可以再试 N 次"。

    RuoYi 也报次数。之前这里不报是想少给爆破脚本一点信息，但那点信息它一次探测就能拿到
    （试到锁为止，阈值是全局配置，对所有账号都一样），而代价是真人用户毫无预警地被锁十
    分钟——他甚至不知道系统有锁这回事，只会以为服务坏了，然后继续重试把锁续下去。

    只改文案，不换异常：状态码和业务码还是各模块自己那一份，前端的分支不受影响。
    """
    mapping = resolve_error_mapping(failed)
    if mapping is None:
        return
    failed.public_message = f"{mapping.message}，还可以再试 {remaining} 次"  # type: ignore[attr-defined]

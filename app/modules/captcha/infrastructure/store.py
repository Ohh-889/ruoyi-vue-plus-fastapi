"""`CaptchaCodeStore` 的 redis 实现。

对标 RuoYi 的 `GlobalConstants.CAPTCHA_CODE_KEY + uuid`。

答案放 redis 而不是进程内存，是因为多节点部署时出题和验答案很可能落在不同的节点上；
带过期的键值存储也正好是"验证码到点自动失效"的天然形状，不需要清理任务。
"""

from __future__ import annotations

from datetime import timedelta

from app.infra.redis import PrefixedRedis
from app.modules.captcha.domain.value_objects import CaptchaCode

#: 验证码都收在这个命名空间下（真实 key 还会带上客户端的全局前缀，见 app/infra/redis）。
#: 单独一个命名空间，运维排查和 `delete_by_pattern("captcha:*")` 才有下手的地方。
_KEY_NAMESPACE = "captcha"


class RedisCaptchaStore:
    """实现 `domain.ports.CaptchaCodeStore`。

    没有继承任何基类就满足了 Protocol——端口用 Protocol 而不是 ABC 的好处（同 order 模块）。
    """

    def __init__(self, redis: PrefixedRedis, *, ttl: timedelta) -> None:
        self._redis = redis
        self._ttl = ttl

    async def save(self, challenge_id: str, code: CaptchaCode) -> None:
        await self._redis.set(_key(challenge_id), code.value, ex=self._ttl)

    async def take(self, challenge_id: str) -> CaptchaCode | None:
        """用 `GETDEL` 一条命令取出并删除。

        **不能写成 GET + DEL 两条**：两个请求同时提交同一个 challenge_id 时，两边都会
        在对方 DEL 之前 GET 到答案，一张验证码就被用了两次——端口注释里说的原子性指的
        就是这个。GETDEL 需要 redis 6.2+（本项目依赖 redis-py 6.x，服务端版本更低的话
        这里要改成 Lua 脚本）。
        """
        raw = await self._redis.getdel(_key(challenge_id))
        if raw is None:
            return None
        return CaptchaCode(raw)


def _key(challenge_id: str) -> str:
    return f"{_KEY_NAMESPACE}:{challenge_id}"

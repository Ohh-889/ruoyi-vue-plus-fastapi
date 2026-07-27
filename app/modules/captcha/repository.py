"""答案的存取。**redis key 的拼法和有效期只出现在这个文件里。**

散到 service 里去写 `redis.set(f"captcha:{...}")` 的话，key 规范和 TTL 会跟着业务代码到处
长，改一次要全局搜索。

答案放 redis 而不是进程内存，是因为多节点部署时出题和验答案很可能落在不同节点上；带过期的
键值存储也正好是"验证码到点自动失效"的天然形状，不需要清理任务。

**普通档这里不定义 Protocol 接口**（CLAUDE.md 2.3）：只有一个实现，抽象出来没有第二个人
实现它。测试要换掉它走 `dependencies.py` + `app.dependency_overrides`，那个口子够用。
"""

from __future__ import annotations

from datetime import timedelta

from app.infra.redis import PrefixedRedis
from app.modules.captcha.constants import KEY_NAMESPACE


class CaptchaRepository:
    def __init__(self, redis: PrefixedRedis, *, ttl: timedelta) -> None:
        self._redis = redis
        self._ttl = ttl

    async def save(self, challenge_id: str, code: str) -> None:
        await self._redis.set(self._key(challenge_id), code, ex=self._ttl)

    async def take(self, challenge_id: str) -> str | None:
        """取出答案并**同时作废**，不存在或已过期返回 None。

        取出即删不是实现细节，是这个方法的核心语义：留着的话，同一张验证码可以被反复提交
        试答案，4 位字符验证码几万次就能撞开——验证码防的正是这种自动化重试。

        用 `GETDEL` 一条命令做，**不能写成 GET + DEL 两条**：两个请求同时提交同一个
        challenge_id 时，两边都会在对方 DEL 之前 GET 到答案，一张验证码就被用了两次。
        GETDEL 需要 redis 6.2+（本项目依赖 redis-py 6.x，服务端版本更低的话改成 Lua 脚本）。
        """
        return await self._redis.getdel(self._key(challenge_id))

    def _key(self, challenge_id: str) -> str:
        return f"{KEY_NAMESPACE}:{challenge_id}"

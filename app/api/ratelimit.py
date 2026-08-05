"""按 IP 给单个接口限次的依赖。

```python
@router.post(
    "/login",
    dependencies=[Depends(rate_limit("login_ip", limit=10, window=timedelta(minutes=5)))],
)
async def login(...): ...
```

用依赖而不是中间件：限流阈值只对具体接口有意义，登录和发码的合理次数差一个数量级。
全站统一限流是网关（Nginx / APISIX）的活，在这里做既拿不到业务语义，也挡不住打不到应用
之前就该被挡掉的流量。

只限 IP 一个维度，不从请求体里取账号名。登录接口按 grantType 分派，密码登录填 username、
邮箱登录填 email、短信登录填 phone，为了取出"这次登录的是谁"要在依赖里判断 grantType，
那是业务判断跑进了接口层，还会把限流焊死在 v1 的字段名上。身份维度由 auth 模块的
LoginLockout 负责，它拿到的是解析好的凭据，key 里还带着租户。

阈值写在路由声明处，不做成配置项。每个场景两个配置项会让 .env 涨到没人看，而这些数字
改一次就得重启，还不如跟着接口一起过 code review。配置里只有一个总开关。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
from http import HTTPStatus

from fastapi import Request

from app.api.deps import RedisDep
from app.config import get_settings
from app.core.clientip import client_ip
from app.core.exceptions import ErrorMapping
from app.infra.redis.ratelimit import check_rate_limit

# 取不到直连地址时所有请求共用的桶。这种部署应该被限住而不是被放行：留一条完全不限流的
# 通路，等于给伪造出来的匿名请求开了后门。uvicorn 一直会填 request.client，真为空说明
# ASGI 服务器不标准，那时宁可把限流收紧。
_UNKNOWN_CLIENT = "unknown"


class RateLimited(Exception):
    """这个标识在窗口内把某个接口的次数用完了。"""

    def __init__(self, action: str, retry_after_seconds: int) -> None:
        super().__init__(f"{action} 已达到限流阈值，{retry_after_seconds} 秒后可重试")
        self.action = action
        self.retry_after_seconds = retry_after_seconds


# 由 app/main.py 在启动时登记进全局映射表。
RATE_LIMIT_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 对外不说是哪个场景、限了多少次、还剩几次。这些是给攻击者标定阈值用的，
    # 真人用户只需要知道等一会儿再来。要等多久由 Retry-After 头给，那个是标准语义。
    RateLimited: ErrorMapping(HTTPStatus.TOO_MANY_REQUESTS, "请求过于频繁，请稍后再试"),
}


def rate_limit(
    action: str,
    *,
    limit: int,
    window: timedelta,
) -> Callable[..., Awaitable[None]]:
    """造一个"这个接口在 window 内最多被同一个 IP 调 limit 次"的依赖。

    action 是这条限流规则的名字，进 redis key。同一个 action 用在两个接口上，它们就共用
    一份配额 —— 发码的邮箱和短信两条路想合起来算总量时可以这么用，否则各给各的名字。
    """

    async def dependency(request: Request, redis: RedisDep) -> None:
        if not get_settings().rate_limit_enabled:
            return

        decision = await check_rate_limit(
            action, _identifier(request), limit=limit, window=window, client=redis
        )
        if not decision.allowed:
            raise RateLimited(action, decision.retry_after)

    return dependency


def _identifier(request: Request) -> str:
    """限谁。

    走 core 那个 client_ip，和操作日志、登录日志用的是同一份判断。这里自己读一遍
    X-Forwarded-For 的话，没挂可信代理的部署里，攻击者每次换一个伪造值就能把限流绕开。
    """
    return client_ip(request) or _UNKNOWN_CLIENT

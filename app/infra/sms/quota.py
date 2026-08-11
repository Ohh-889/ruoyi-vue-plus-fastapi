"""按手机号计当天已经发了几条，超了就不再发。

对应 sms4j 的 `account-max`（RuoYi 那份 yml 里配 30）。放在设施层而不是某个用例里：
`app/modules/smscode/` 的 60 秒冷却只保护验证码那一条路径，第二个调用方直接拿 SmsSender
发就绕过去了，而短信是按条计费的。

它挡的是同一个号被反复发。有人卡着冷却间隔刷一整天能刷出一千多条，日限把这条路堵上。
**挡不住换一批号码轮着发**：一万个号各发一条，每个号都没超限，账单照样烧掉一万条。
那需要一道全局日限量，本项目还没有。

计数按本地时区的自然日切分，和 `app/infra/redis/sequence.py` 的发号周期一致。多节点部署时
各节点时区必须一致，否则同一时刻会算出不同的日期串，各算各的额度。
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from app.infra.redis.client import PrefixedRedis
from app.infra.redis.counter import incr_with_ttl
from app.infra.sms.exceptions import SmsQuotaExceeded

# 额度计数收在这个命名空间下，方便运维单独观察。
# global 开头表示不按租户隔离：发码发生在登录之前，那时还不知道租户是谁。
_KEY_NAMESPACE = "global:sms:quota"


def _now() -> datetime:
    # 单独抽出来，测试里可以换掉它来伪造日期
    return datetime.now()


class DailyQuota:
    """单个手机号的当日发送额度。"""

    def __init__(self, max_per_day: int, *, client: PrefixedRedis | None = None) -> None:
        self._max_per_day = max_per_day
        self._client = client

    async def take(self, phone: str) -> None:
        """占掉这个号今天的一条额度，占不到就抛 SmsQuotaExceeded。

        在发送之前调，而且**发送失败不退还**：退的话，一个发不出去的号码就成了不限量的
        重试入口。这和发码冷却失败不回滚是同一个取舍。
        """
        now = _now()
        key = f"{_KEY_NAMESPACE}:{now:%Y%m%d}:{phone}"
        # TTL 只到今天结束，跨天天然从 1 重新开始，不需要清理任务。
        # 不像发号器那样多留一小时余量：节点时钟差几秒最多让某个号在跨天那一刻多发一条，
        # 而发号器那边差几秒会发出重复单号。
        ttl = datetime.combine(now.date() + timedelta(days=1), time.min) - now

        if await incr_with_ttl(key, ttl=ttl, client=self._client) > self._max_per_day:
            raise SmsQuotaExceeded(f"该号码今日短信已达 {self._max_per_day} 条上限")

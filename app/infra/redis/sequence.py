"""业务单号发号器：生成 `ORD20250727000001` 这类给人看、能排序、按周期归零的编号。

**不是主键生成器。** 主键该用数据库自增或雪花 ID；这里产出的是要打印在合同、订单、工单上，
运营会拿去搜索、按日期归档的业务编号，所以格式固定、位数对齐、肉眼能看出日期和业务类型。

实现是 redis `INCR`，周期串直接进 key（`seq:ORD20250727`），所以跨周期天然从 1 重新开始，
不需要定时任务清零，计数器过期后自动回收。

思路来自 RuoYi 的 `SequenceUtils`，但去掉了它的两处设计取舍：

- **不做批量预取**（Redisson `RIdGenerator` 的 `allocationSize`，RuoYi 里被误称为"步长"）。
  预取能省往返，代价是进程重启时预留区间内没发完的号直接作废，单号会成段跳空。发票、
  合同这类场景不接受跳号，而发号本身不是热点路径，省这一次往返换不来什么。
- **TTL 按"离本周期结束还有多久"算，且只在计数器创建时设置**，不是固定 1 天 + 每次发号重置。
  RuoYi 那种滑动过期实际不会出事（要连续 24 小时不发号，那天早过完了），但它把正确性建立在
  "一直有流量"上。按周期剩余时间算是自证的：计数器一定活到本周期结束，与流量无关。
- **不接受"指定时间发号"**（RuoYi 的 `getDateId(..., LocalDate time)`）。补历史数据时传一个
  过去的日期，那天的计数器早过期了，会从 1 重新开始发出和当初重复的单号。要补数据请直接
  沿用原单号，或另开一套带补录标记的前缀。

单号里的日期取应用所在时区的本地时间。**多节点部署时各节点时区必须一致**，否则同一时刻会
算出不同的周期串，各自从 1 开始发号。
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from enum import StrEnum

from app.infra.redis.client import PrefixedRedis, get_redis_client

logger = logging.getLogger(__name__)

# 计数器都收在这个命名空间下，方便运维单独观察，也让 delete_by_pattern("seq:*") 有意义。
_KEY_NAMESPACE = "seq"

# 时钟不完全同步的节点可能在周期边界上仍然算出上一个周期的 key，那时计数器必须还活着，
# 否则它会从 1 重新开始，发出重复单号。一小时远超正常 NTP 误差，代价只是每个周期多留一个
# 几十字节的 key 一小时。
_TTL_MARGIN = timedelta(hours=1)

# INCR 和 PEXPIRE 必须原子：分两条命令发，进程在中间挂掉就留下一个永不过期的计数器。
# 只在计数器刚创建（value == 1）时设置过期时间，避免把 TTL 变成滑动的；PTTL < 0 是兜底，
# 防止有人手工建了个没有 TTL 的同名 key 导致它永远漏在那里。
_INCR_WITH_TTL = """
local ttl = tonumber(ARGV[1])
local value = redis.call('INCR', KEYS[1])
if ttl > 0 and (value == 1 or redis.call('PTTL', KEYS[1]) < 0) then
    redis.call('PEXPIRE', KEYS[1], ttl)
end
return value
"""
# 用 EVAL 而不是 EVALSHA：脚本两百来字节，发号又不是热点路径，为省这点带宽引一层脚本缓存
# 不划算。真成瓶颈了再换 register_script。


class Period(StrEnum):
    """计数器的归零周期。周期串会进 key，也会出现在单号里。"""

    YEAR = "year"
    MONTH = "month"
    DAY = "day"
    SECOND = "second"


_PERIOD_FORMAT: dict[Period, str] = {
    Period.YEAR: "%Y",
    Period.MONTH: "%Y%m",
    Period.DAY: "%Y%m%d",
    Period.SECOND: "%Y%m%d%H%M%S",
}
# 没有 HOUR / MINUTE：它们既不是业务上会说的归零周期，落到单号里也看不出意义。
# 真需要时补一行格式 + 一个 _period_end 分支即可。


def _now() -> datetime:
    # 单独抽出来，测试里可以换掉它来伪造时间
    return datetime.now()


def _period_end(period: Period, now: datetime) -> datetime:
    """本周期结束的时刻，也就是这个计数器最后一次可能被用到的时间。"""
    if period is Period.YEAR:
        return datetime(now.year + 1, 1, 1)
    if period is Period.DAY:
        return datetime.combine(now.date() + timedelta(days=1), time.min)
    if period is Period.MONTH:
        # 加 31 天必定落进下个月，再归到 1 号，避开各月天数不同
        next_month = (now.date().replace(day=1) + timedelta(days=31)).replace(day=1)
        return datetime.combine(next_month, time.min)
    return now.replace(microsecond=0) + timedelta(seconds=1)


async def next_value(
    key: str,
    *,
    ttl: timedelta | None,
    client: PrefixedRedis | None = None,
) -> int:
    """把 key 上的计数器加一并返回，从 1 开始。

    `ttl` 只在计数器**创建时**生效，后续发号不会续期——想要固定活多久就传 timedelta，
    想要永不过期传 None（那样 key 会一直留在 redis 里，请自己想清楚谁来清理）。

    这是 `next_serial` 的底层原语，也可以直接用来做"每日下单次数"一类的限额计数。
    """
    if not key:
        raise ValueError("key 不能为空——空 key 会让所有调用方共用 seq: 这一个计数器")

    redis = client or get_redis_client()
    ttl_ms = int(ttl.total_seconds() * 1000) if ttl is not None else -1
    value = await redis.eval(_INCR_WITH_TTL, 1, f"{_KEY_NAMESPACE}:{key}", ttl_ms)
    return int(value)


async def next_serial(
    prefix: str,
    *,
    period: Period = Period.DAY,
    width: int = 6,
    include_prefix: bool = True,
    client: PrefixedRedis | None = None,
) -> str:
    """生成 `前缀 + 周期 + 补零序号` 的业务单号。

    >>> await next_serial("ORD")                      # ORD20250727000001
    >>> await next_serial("CT", period=Period.MONTH)  # CT202507000001
    >>> await next_serial("PAY", period=Period.SECOND, width=3)  # PAY20250727153042001

    `width` 决定序号补零到几位，只影响观感不影响唯一性。**超出 width 时序号会自然变长，
    不会报错**——单号仍然唯一，为了对齐让下单直接失败是本末倒置；但会记一条 warning，
    因为定长解析的下游会被更长的单号打到。按业务峰值的十倍来选 width。

    `include_prefix=False` 只把前缀从**单号**里去掉（给只收纯数字单号的外部系统用），
    计数器仍然按 prefix 分开，所以各业务的序号照旧各自连续、不会互相挤号。
    **代价是不同业务在同一周期内会生成看起来一样的单号**（`ORD` 和 `PAY` 都发出
    `20250727000001`），所以只在单一业务线内用，别在会汇总到一张表里的场景用。
    """
    if not prefix:
        raise ValueError(
            "prefix 不能为空——空前缀会让所有业务共用一个计数器，"
            "单号既看不出属于哪种业务，各业务自己的编号也会跳号"
        )

    now = _now()
    period_str = now.strftime(_PERIOD_FORMAT[period])
    period_key = f"{prefix}{period_str}"
    ttl = _period_end(period, now) - now + _TTL_MARGIN
    value = await next_value(period_key, ttl=ttl, client=client)

    serial = str(value)
    if len(serial) > width:
        logger.warning(
            "单号序号已超出 %d 位：%s 发到 %s，定长解析的下游会出错，请调大 width",
            width,
            period_key,
            serial,
        )
    return f"{period_key if include_prefix else period_str}{serial.zfill(width)}"

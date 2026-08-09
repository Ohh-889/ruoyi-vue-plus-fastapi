"""渠道适配器契约。加一个渠道 = 加一个实现 + 注册一行，投递流程一行不用改。

# 两类异常必须分开

投递器不猜异常类型：可重试的（网络抖动、服务商 5xx、限流）和不可重试的（地址无效、
模板未报备、内容违规）走完全不同的分支 —— 前者退避重试，后者直接进死信。混在一起的
后果是"地址填错的那条一直重试到次数用尽"，白占 8 次投递额度还延迟了告警。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.modules.notification.constants import Channel, Intent
from app.modules.notification.templates import ChannelPayload


class ChannelError(Exception):
    """渠道投递失败的基类。"""


class ChannelRetryable(ChannelError):
    """这次不行，过一会儿可能行。网络抖动、服务商 5xx、被限流。"""


class ChannelPermanent(ChannelError):
    """重试也不会好。地址无效、模板未报备、内容被拒。"""


class ChannelDisabled(ChannelPermanent):
    """渠道没启用。

    是 Permanent 的子类，所以投递器会把它标成 cancelled 而不是反复重试 ——
    P0 只实现邮件，规则里出现 sms 时走这条路，不报错也不占重试额度。
    """


@dataclass(frozen=True, slots=True)
class DeliveryTarget:
    """投递目标。地址由投递器从用户档案里查好传进来 —— 适配器不查库。"""

    user_id: int
    email: str | None = None
    phone: str | None = None
    locale: str = "zh-CN"


class ChannelAdapter(Protocol):
    """一个外发渠道。"""

    name: Channel
    # 能承载哪些 intent。短信只发 transactional/alerting —— 用短信发"有人评论了你的文档"
    # 是在烧钱也在烧用户耐心。
    supports: frozenset[Intent]

    async def send(self, target: DeliveryTarget, payload: ChannelPayload) -> str:
        """发一次，返回服务商侧的追踪 id（写进 delivery.provider_id）。

        用户报"没收到"时，凭它能在本模块的日志、服务商的投递记录和退信报文里查到同一条，
        否则只剩时间戳和收件人可以对，对不准。
        """
        ...

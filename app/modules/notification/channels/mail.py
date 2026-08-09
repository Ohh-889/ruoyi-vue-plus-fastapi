"""邮件适配器。P0 唯一实现的外部渠道。

只包一层现成的 `app.infra.mail.Mailer`：连接管理、身份回落、异常翻译都在那边，
这里只做"通知模块的异常语义 ← 邮件设施的异常"这一次映射。
"""

from __future__ import annotations

import structlog

from app.infra.mail import Mailer
from app.infra.mail.exceptions import MailConfigError, MailDeliveryError, MailMessageError
from app.modules.notification.channels.base import (
    ChannelDisabled,
    ChannelPermanent,
    ChannelRetryable,
    DeliveryTarget,
)
from app.modules.notification.constants import Channel, Intent
from app.modules.notification.templates import ChannelPayload, MailPayload

logger = structlog.get_logger(__name__)


class MailAdapter:
    name = Channel.EMAIL
    # 邮件承载所有 intent：它是站内之外唯一"用户一定看得到"的渠道，
    # 而 informational 走不走邮件由偏好矩阵决定，不由这里限制。
    supports = frozenset(Intent)

    def __init__(self, mailer: Mailer) -> None:
        self._mailer = mailer

    async def send(self, target: DeliveryTarget, payload: ChannelPayload) -> str:
        if not isinstance(payload, MailPayload):
            raise ChannelPermanent(f"邮件渠道收到了 {type(payload).__name__}")
        if not target.email:
            # 没有邮箱不是"以后会有"，重试没有意义
            raise ChannelPermanent(f"用户 {target.user_id} 没有邮箱地址")

        try:
            return await self._mailer.send(
                to=[target.email],
                subject=payload.subject,
                text=payload.text,
                html=payload.html,
            )
        except MailConfigError as exc:
            # 配置问题：重试到次数用尽也不会好，而且会刷一堆一样的错误日志
            raise ChannelDisabled(str(exc)) from exc
        except MailMessageError as exc:
            # 地址被服务器拒了、附件超限 —— 重发一样被拒
            raise ChannelPermanent(str(exc)) from exc
        except MailDeliveryError as exc:
            # SMTP 连接失败、超时、临时性 4xx
            raise ChannelRetryable(str(exc)) from exc

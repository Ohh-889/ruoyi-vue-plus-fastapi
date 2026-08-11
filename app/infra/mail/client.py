"""发信：组装一封信、交给 SMTP、记一条查得回来的日志。

Mailer 负责一次发信的流程，真正碰 socket 的是 transport。拆成两块是为了单测不用起
SMTP 服务器：塞一个假 transport 就能验证身份回落、异常翻译和日志，跑得比连真服务器
快几个数量级，也不会因为对方限流而随机失败。

配置从构造参数进来而不是在方法里读全局 settings，于是测试可以直接塞假配置；将来要按
租户用不同的 SMTP，每个租户建一个 Mailer 就行，这里一行不用改。
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from email.message import EmailMessage
from typing import Protocol, runtime_checkable

import aiosmtplib
import structlog
from aiosmtplib import (
    SMTPAuthenticationError,
    SMTPException,
    SMTPRecipientRefused,
    SMTPRecipientsRefused,
    SMTPSenderRefused,
)
from pydantic import ByteSize

from app.config import get_settings
from app.infra.mail.config import MailAccount, MailConfig, Sender, resolve_sender
from app.infra.mail.exceptions import MailConfigError, MailDeliveryError, MailMessageError
from app.infra.mail.message import Attachment, build_message

logger = structlog.get_logger(__name__)

# 地址被服务器拒了，重发一样会被拒
_ADDRESS_REJECTED = (SMTPRecipientsRefused, SMTPRecipientRefused, SMTPSenderRefused)


@runtime_checkable
class MailTransport(Protocol):
    """把拼好的信送出去。换成别的发信方式（服务商 HTTP API）时实现这个即可。"""

    async def send(self, message: EmailMessage, sender: Sender) -> None: ...


class SmtpTransport:
    """aiosmtplib 实现，每次发信新建连接。

    不复用连接是刻意的：长连接要处理保活、并发独占和服务商的单连接发信数上限，
    而发信不是热点路径。真压出瓶颈了再说。
    """

    def __init__(self, config: MailConfig) -> None:
        self._config = config

    async def send(self, message: EmailMessage, sender: Sender) -> None:
        config = self._config
        await aiosmtplib.send(
            message,
            hostname=config.host,
            port=config.port,
            # 空账号要传 None，传空串会让客户端拿着空用户名去 AUTH
            username=sender.user or None,
            password=sender.password or None,
            timeout=config.timeout,
            use_tls=config.use_ssl,
            # 没开 STARTTLS 时传 None 而不是 False：None 表示服务器支持就升级，False 是
            # 明确禁止升级，会让 25 端口上的账号密码走明文。
            start_tls=True if config.use_starttls else None,
        )


class Mailer:
    """发信入口。"""

    def __init__(self, config: MailConfig, *, transport: MailTransport | None = None) -> None:
        self._config = config
        self._transport = transport or SmtpTransport(config)

    async def send(
        self,
        *,
        to: Sequence[str],
        subject: str,
        text: str,
        html: str | None = None,
        cc: Sequence[str] = (),
        attachments: Sequence[Attachment] = (),
        account: MailAccount | None = None,
    ) -> str:
        """发一封信，返回这封信的 Message-ID。

        text 是纯文本正文，html 传了就同时带一份 HTML 版本，客户端自己挑。

        调用方应该把返回值记进自己的业务日志。用户报"没收到"时，凭它能在本模块的日志、
        服务商的投递记录和退信报文里查到同一封信，否则只剩时间戳和收件人可以对，对不准。
        """
        if not self._config.enabled:
            raise MailConfigError("邮件服务未启用，请打开 MAIL_ENABLED 并配好 SMTP")

        _check_attachment_size(attachments, self._config.attachment_max_bytes)

        sender = resolve_sender(self._config, account)
        message = build_message(
            sender=sender.from_addr,
            to=to,
            subject=subject,
            text=text,
            html=html,
            cc=cc,
            attachments=attachments,
        )
        message_id = str(message["Message-ID"])

        started = time.perf_counter()
        try:
            await self._transport.send(message, sender)
        except Exception as exc:
            # 收件人地址不进日志：日志的可见范围比这次请求大得多，凭 message_id 就够定位。
            logger.warning(
                "邮件发送失败",
                message_id=message_id,
                host=self._config.host,
                recipients=len(to),
                elapsed_ms=_elapsed_ms(started),
                reason=str(exc),
            )
            translated = _translate(exc)
            if translated is exc:
                raise
            raise translated from exc

        logger.info(
            "邮件已发送",
            message_id=message_id,
            host=self._config.host,
            recipients=len(to),
            attachments=len(attachments),
            elapsed_ms=_elapsed_ms(started),
        )
        return message_id


def _check_attachment_size(attachments: Sequence[Attachment], limit_bytes: int) -> None:
    """附件总大小超了就当场拒，不进拼信。

    拦在拼信之前有两个原因：附件在信里是 base64，编完比原始字节大三分之一，拼出来的那份
    副本和原始字节会同时占着内存；而服务商的大小限制要等整封信传上去才会以退信告知，
    那时候带宽和等待时间都已经花掉了。
    """
    total = sum(len(attachment.content) for attachment in attachments)
    if total > limit_bytes:
        raise MailMessageError(
            f"附件总大小 {ByteSize(total).human_readable()} 超过上限 "
            f"{ByteSize(limit_bytes).human_readable()}，请改用文件链接，"
            "或调大 MAIL_ATTACHMENT_MAX_SIZE"
        )


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _translate(exc: Exception) -> Exception:
    """把 SMTP 的技术异常翻成按"重试有没有用"分类的邮件异常。

    认不出的原样返回，让它照常上抛。一律包成 MailDeliveryError 会让调用方以为重试有用，
    也会把真正的 bug 藏进一个看起来正常的 503。
    """
    if isinstance(exc, _ADDRESS_REJECTED):
        return MailMessageError(f"收件人或发件人被服务器拒绝：{exc}")
    if isinstance(exc, SMTPAuthenticationError):
        return MailConfigError(f"SMTP 认证失败，检查 MAIL_USER / MAIL_PASSWORD：{exc}")
    if isinstance(exc, SMTPException):
        # 连不上、超时、对方限流都在这里。SMTPConnectError 已经把底层的 OSError
        # （DNS 解析失败、证书错误）包进来了，不用另外接 OSError。
        return MailDeliveryError(f"SMTP 交互失败：{exc}")
    if isinstance(exc, ValueError):
        return MailConfigError(f"SMTP 参数不合法：{exc}")
    return exc


# --- 全局单例 ---------------------------------------------------------------
# 定时任务、CLI、消息消费者拿不到 Request，需要一条不依赖请求上下文的入口。
# 惰性创建，让测试能在第一次使用前换掉它，也避免 import 阶段就读配置。
# 没有 close_mailer：每次发信新建 SMTP 连接，进程里不留要释放的资源。改成连接复用时
# 要补一个，并挂进 lifespan。

_mailer: Mailer | None = None


def get_mailer() -> Mailer:
    global _mailer
    if _mailer is None:
        _mailer = Mailer(MailConfig.from_settings(get_settings()))
    return _mailer


def set_mailer(mailer: Mailer | None) -> None:
    """测试用：替换单例。传 None 表示重置。"""
    global _mailer
    _mailer = mailer

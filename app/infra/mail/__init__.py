"""邮件设施：发信客户端本身，以及拼信、解析发件身份这两块。

    client.py      发信流程 + SMTP transport + 异常翻译 + 全局单例
    config.py      SMTP 连接配置、按次覆盖的账号、身份回落规则
    message.py     按 RFC 5322 拼 EmailMessage（Date / Message-ID / 纯文本兜底 / 附件）
    exceptions.py  三类邮件异常和它们对外的 HTTP 表现

按改动理由分文件：拼信的人关心 MIME 结构和邮件头，配身份的人关心回落顺序，两拨人不需要
读懂对方。client.py 里的 transport 和 Mailer 是同一件事的两半，Mailer 直接构造 transport，
拆开只会让一次发信的流程散在两个文件里。

用法：

    from app.infra.mail import get_mailer

    message_id = await get_mailer().send(
        to=["someone@example.com"],
        subject="验证码",
        text="您的验证码是 123456，5 分钟内有效。",
    )

已知缺口：不支持 Bcc 和 Reply-To，不做失败重试，模板渲染由调用方自己做。
"""

from app.infra.mail.client import (
    Mailer,
    MailTransport,
    SmtpTransport,
    get_mailer,
    set_mailer,
)
from app.infra.mail.config import MailAccount, MailConfig, Sender
from app.infra.mail.exceptions import (
    MAIL_ERROR_MAPPINGS,
    MailConfigError,
    MailDeliveryError,
    MailError,
    MailMessageError,
)
from app.infra.mail.message import Attachment

__all__ = [
    "MAIL_ERROR_MAPPINGS",
    "Attachment",
    "MailAccount",
    "MailConfig",
    "MailConfigError",
    "MailDeliveryError",
    "MailError",
    "MailMessageError",
    "MailTransport",
    "Mailer",
    "Sender",
    "SmtpTransport",
    "get_mailer",
    "set_mailer",
]

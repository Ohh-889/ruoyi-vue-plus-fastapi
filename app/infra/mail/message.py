"""按 RFC 5322 拼一封信。纯计算，不碰网络。

三件标准库和 SMTP 库都不会替你做、缺了会被当成垃圾邮件的事：

- 补 Date 和 Message-ID。RFC 5322 里 Date 是必填头，Message-ID 用来去重、串会话线程、
  在退信报文和服务商投递日志里定位这封信。正经邮件客户端都会加，不加的基本只有脚本群发，
  于是"两者皆无"成了反垃圾引擎很强的负面特征。
- HTML 正文一律配一份纯文本 alternative。只有 text/html 的信在纯文本客户端里是空白，
  反垃圾评分也会扣。这里把 text 设成必填参数，让"忘了写纯文本版"在类型上就不成立。
- 把标准库抛的 ValueError 翻译成 MailMessageError。标题里带换行会被 email 包直接拒绝
  （头注入在这一层就堵死了），但抛出来的是 ValueError，不接住会变成一个 500。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr

from app.infra.mail.exceptions import MailMessageError

_FALLBACK_CONTENT_TYPE = "application/octet-stream"


@dataclass(frozen=True, slots=True)
class Attachment:
    """一个附件。

    content 是字节内容，不是服务器上的路径。只认字节，调用方就没法把一个用户可控的路径
    传进来读走任意文件，同时上传的文件和程序现生成的字节（报表、二维码）走同一条路。
    """

    filename: str
    content: bytes
    content_type: str = _FALLBACK_CONTENT_TYPE


def build_message(
    *,
    sender: str,
    to: Sequence[str],
    subject: str,
    text: str,
    html: str | None = None,
    cc: Sequence[str] = (),
    attachments: Sequence[Attachment] = (),
) -> EmailMessage:
    """组装一封可以直接交给 SMTP 的信，Message-ID 已经生成好。

    sender 可以是纯地址，也可以是 `客服 <no-reply@example.com>` 这种带显示名的形式。
    """
    if not to:
        raise MailMessageError("收件人不能为空")

    _, sender_addr = parseaddr(sender)
    local_part, _, sender_domain = sender_addr.rpartition("@")
    if not local_part or not sender_domain:
        raise MailMessageError(f"发件人地址不合法：{sender!r}")

    message = EmailMessage()
    try:
        message["From"] = sender
        message["To"] = ", ".join(to)
        if cc:
            # aiosmtplib 会把 Cc 里的地址一并算进收件人，不用另外拼一份 recipients
            message["Cc"] = ", ".join(cc)
        message["Subject"] = subject
        message["Date"] = formatdate(localtime=True)
        # 域名取发件地址的，而不是 make_msgid 默认的本机 hostname：容器里那个多半是一串
        # 随机 ID，和发件域对不上同样会被扣分。
        message["Message-ID"] = make_msgid(domain=sender_domain)

        message.set_content(text)
        if html is not None:
            # 自动把上面的纯文本正文升级成 multipart/alternative，客户端挑一个能显示的
            message.add_alternative(html, subtype="html")

        for attachment in attachments:
            maintype, subtype = _split_content_type(attachment.content_type)
            message.add_attachment(
                attachment.content,
                maintype=maintype,
                subtype=subtype,
                filename=attachment.filename,
            )
    except ValueError as exc:
        # 标准库对头部值和 MIME 类型的校验都走 ValueError，内容是调用方给的，
        # 属于请求不合法而不是服务端故障
        raise MailMessageError(f"邮件内容不合法：{exc}") from exc

    return message


def _split_content_type(content_type: str) -> tuple[str, str]:
    """拆成 add_attachment 要的 maintype / subtype，拆不出就当二进制流。

    前端上传带上来的 Content-Type 什么都可能是，空串和缺斜杠都得兜住。
    """
    maintype, _, subtype = content_type.partition("/")
    if not maintype or not subtype:
        maintype, _, subtype = _FALLBACK_CONTENT_TYPE.partition("/")
    return maintype, subtype

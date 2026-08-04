"""发件身份：部署时定的默认配置，以及调用时按次覆盖的账号。

一次发信到底用哪个邮箱登录、信上署谁的名，由 MailConfig 和 MailAccount 共同决定。
两者放在一起，因为改其中一个几乎总要同时看另一个的回落规则。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings
from app.infra.mail.exceptions import MailConfigError


@dataclass(frozen=True, slots=True)
class MailConfig:
    """SMTP 连接参数和默认发件身份。

    frozen 让它可以被多个协程共享而不用担心谁改了谁。
    """

    host: str = ""
    port: int = 465
    user: str = ""
    password: str = ""
    from_addr: str = ""
    use_ssl: bool = True
    use_starttls: bool = False
    timeout: float = 10.0
    attachment_max_mb: float = 10.0
    enabled: bool = True

    def __post_init__(self) -> None:
        if not self.enabled:
            # 没启用就不校验：默认部署不配 SMTP，构造一个空配置不该让应用起不来
            return
        if not self.host:
            raise MailConfigError("MAIL_ENABLED 打开时 MAIL_HOST 不能为空")
        if self.use_ssl and self.use_starttls:
            raise MailConfigError(
                "MAIL_SSL 和 MAIL_STARTTLS 不能同时开启：465 端口用 SSL，587 端口用 STARTTLS。"
                "同时开会在发第一封信时才报错，那时才发现太晚了"
            )
        if self.timeout <= 0:
            raise MailConfigError(f"MAIL_TIMEOUT 必须大于 0，当前是 {self.timeout}")
        if self.attachment_max_mb <= 0:
            raise MailConfigError(
                f"MAIL_ATTACHMENT_MAX_MB 必须大于 0，当前是 {self.attachment_max_mb}。"
                "想让附件不受限就把它调得足够大，0 会让每一封带附件的信都发不出去"
            )

    @property
    def attachment_max_bytes(self) -> int:
        return int(self.attachment_max_mb * 1024 * 1024)

    @classmethod
    def from_settings(cls, settings: Settings) -> MailConfig:
        return cls(
            host=settings.mail_host,
            port=settings.mail_port,
            user=settings.mail_user,
            password=settings.mail_password,
            from_addr=settings.mail_from,
            use_ssl=settings.mail_ssl,
            use_starttls=settings.mail_starttls,
            timeout=settings.mail_timeout,
            attachment_max_mb=settings.mail_attachment_max_mb,
            enabled=settings.mail_enabled,
        )


@dataclass(frozen=True, slots=True)
class MailAccount:
    """按次覆盖发件身份，空字段回落到 MailConfig。

    每次发信现构造一个，不去改共享配置，并发发信之间互不干扰，也不会有上一次的残留。
    只能覆盖身份，换 SMTP 服务器请另建一个 Mailer。
    """

    from_addr: str = ""
    user: str = ""
    password: str = ""


@dataclass(frozen=True, slots=True)
class Sender:
    """一次发信最终用的身份。"""

    from_addr: str
    user: str
    password: str


def resolve_sender(config: MailConfig, account: MailAccount | None) -> Sender:
    """把按次账号和全局配置合成这次发信真正用的身份。

    两条回落规则都是为了不让 From 和登录身份对不上，多数服务商会以伪造发件人为由拒收：

    - 账号和密码作为一对整体覆盖。只换 user 却沿用配置里的密码，登录必然失败，而 SMTP
      的认证错误看不出是哪一半配错了。
    - from_addr 空缺时先回落到本次的 user，再考虑配置里的默认发件地址。只传了账号密码
      换邮箱发信是最常见的用法，此时信上署名必须跟着换。
    """
    account = account or MailAccount()

    if account.user:
        user, password = account.user, account.password
    else:
        user, password = config.user, config.password

    return Sender(
        from_addr=account.from_addr or account.user or config.from_addr or config.user,
        user=user,
        password=password,
    )

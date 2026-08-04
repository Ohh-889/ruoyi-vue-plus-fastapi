import pytest

from app.config import Settings
from app.infra.mail import MailAccount, MailConfig, MailConfigError
from app.infra.mail.config import resolve_sender


def test_ssl_and_starttls_together_fail_at_construction() -> None:
    """两个都开会在 aiosmtplib 发信时抛 ValueError，那时才发现等于第一封信白丢。"""
    with pytest.raises(MailConfigError, match="不能同时开启"):
        MailConfig(host="smtp.example.com", use_ssl=True, use_starttls=True)


def test_enabled_config_requires_a_host() -> None:
    with pytest.raises(MailConfigError, match="MAIL_HOST"):
        MailConfig(host="")


def test_non_positive_timeout_is_rejected() -> None:
    with pytest.raises(MailConfigError, match="MAIL_TIMEOUT"):
        MailConfig(host="smtp.example.com", timeout=0)


def test_non_positive_attachment_limit_is_rejected() -> None:
    """0 会让每一封带附件的信都发不出去，而且是发的时候才发现。"""
    with pytest.raises(MailConfigError, match="MAIL_ATTACHMENT_MAX_MB"):
        MailConfig(host="smtp.example.com", attachment_max_mb=0)


def test_the_attachment_limit_is_read_in_bytes() -> None:
    config = MailConfig(host="smtp.example.com", attachment_max_mb=2.5)

    assert config.attachment_max_bytes == 2621440


def test_disabled_config_skips_validation() -> None:
    """默认部署不配 SMTP，构造一个空配置不该让应用起不来。"""
    config = MailConfig(enabled=False, use_ssl=True, use_starttls=True)

    assert config.host == ""


def test_from_settings_carries_every_field() -> None:
    settings = Settings(
        mail_enabled=True,
        mail_host="smtp.example.com",
        mail_port=587,
        mail_user="ops@example.com",
        mail_password="secret",
        mail_from="客服 <no-reply@example.com>",
        mail_ssl=False,
        mail_starttls=True,
        mail_timeout=3.0,
        mail_attachment_max_mb=25.0,
    )

    config = MailConfig.from_settings(settings)

    assert config == MailConfig(
        host="smtp.example.com",
        port=587,
        user="ops@example.com",
        password="secret",
        from_addr="客服 <no-reply@example.com>",
        use_ssl=False,
        use_starttls=True,
        timeout=3.0,
        attachment_max_mb=25.0,
        enabled=True,
    )


def test_no_account_uses_the_configured_identity(config: MailConfig) -> None:
    sender = resolve_sender(config, None)

    assert sender.from_addr == "客服 <no-reply@example.com>"
    assert sender.user == "ops@example.com"
    assert sender.password == "secret"


def test_overriding_the_user_also_moves_the_from_address(config: MailConfig) -> None:
    """只传账号密码换邮箱发信时，From 必须跟着换，否则和登录身份对不上会被拒收。"""
    sender = resolve_sender(config, MailAccount(user="sales@example.com", password="other"))

    assert sender.from_addr == "sales@example.com"
    assert sender.user == "sales@example.com"


def test_overriding_the_user_never_reuses_the_configured_password(config: MailConfig) -> None:
    """密码跟着账号走。混用会登录失败，而 SMTP 的认证错误看不出是哪一半配错了。"""
    sender = resolve_sender(config, MailAccount(user="sales@example.com"))

    assert sender.password == ""


def test_explicit_from_address_wins(config: MailConfig) -> None:
    account = MailAccount(from_addr="账单 <billing@example.com>", user="sales@example.com")

    sender = resolve_sender(config, account)

    assert sender.from_addr == "账单 <billing@example.com>"
    assert sender.user == "sales@example.com"


def test_from_address_falls_back_to_the_login_user_when_nothing_is_configured() -> None:
    config = MailConfig(host="smtp.example.com", user="ops@example.com")

    sender = resolve_sender(config, None)

    assert sender.from_addr == "ops@example.com"

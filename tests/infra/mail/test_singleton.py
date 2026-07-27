import pytest

from app.api.deps import get_mailer_dep
from app.infra.mail import MailConfig, Mailer, get_mailer, set_mailer

from .conftest import RecordingTransport


@pytest.fixture(autouse=True)
def _reset_singleton():
    """别让单例在用例之间串味。"""
    set_mailer(None)
    yield
    set_mailer(None)


def test_singleton_is_reused() -> None:
    assert get_mailer() is get_mailer()


def test_singleton_reads_settings() -> None:
    """默认配置里邮件是关的，构造它不该因为没配 SMTP 而失败。"""
    assert get_mailer()._config.enabled is False


def test_dependency_returns_the_singleton() -> None:
    assert get_mailer_dep() is get_mailer()


async def test_set_mailer_swaps_in_a_fake() -> None:
    """定时任务、CLI 拿不到 Request，靠这个换掉发信实现。"""
    transport = RecordingTransport()
    set_mailer(
        Mailer(MailConfig(host="smtp.example.com", user="ops@example.com"), transport=transport)
    )

    await get_mailer().send(to=["someone@example.com"], subject="标题", text="正文")

    assert transport.last_message["Subject"] == "标题"

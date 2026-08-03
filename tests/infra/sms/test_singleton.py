import pytest

from app.api.deps import get_sms_sender_dep
from app.infra.sms import SmsConfig, SmsSender, get_sms_sender, set_sms_sender

from .conftest import PHONE, TEMPLATE_ID, RecordingTransport


@pytest.fixture(autouse=True)
def _reset_singleton():
    """别让单例在用例之间串味。"""
    set_sms_sender(None)
    yield
    set_sms_sender(None)


def test_singleton_is_reused() -> None:
    assert get_sms_sender() is get_sms_sender()


def test_singleton_reads_settings() -> None:
    """默认配置就能构造出一个能用的 sender，不需要任何服务商账号。"""
    assert get_sms_sender()._config.provider == "log"


def test_dependency_returns_the_singleton() -> None:
    assert get_sms_sender_dep() is get_sms_sender()


async def test_set_sms_sender_swaps_in_a_fake() -> None:
    """定时任务、CLI 拿不到 Request，靠这个换掉发送实现。"""
    transport = RecordingTransport()
    set_sms_sender(SmsSender(SmsConfig(), transport=transport))

    await get_sms_sender().send(to=PHONE, template_id=TEMPLATE_ID, params={"code": "123456"})

    assert transport.last.phone == PHONE

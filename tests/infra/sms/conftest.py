"""短信设施测试用的替身。"""

from __future__ import annotations

import pytest

from app.infra.sms import SmsConfig, SmsMessage

PHONE = "13800138000"
SIGN_NAME = "某某科技"
TEMPLATE_ID = "SMS_123456"


class RecordingTransport:
    """记下发过的短信，不连任何服务商。

    可以指定一个异常，用来验证 SmsSender 的失败日志和异常上抛。
    """

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.sent: list[SmsMessage] = []

    async def send(self, message: SmsMessage) -> str:
        self.sent.append(message)
        if self.error is not None:
            raise self.error
        return "receipt-1"

    @property
    def last(self) -> SmsMessage:
        return self.sent[-1]


@pytest.fixture
def config() -> SmsConfig:
    return SmsConfig(sign_name=SIGN_NAME)


@pytest.fixture
def transport() -> RecordingTransport:
    return RecordingTransport()

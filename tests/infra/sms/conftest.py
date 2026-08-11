"""短信设施测试用的替身。"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app.infra.sms import SmsConfig, SmsMessage
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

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


# 额度计数跑在 fakeredis 上不用替身：INCR 的原子性和 TTL 正是要测的东西，换成内存字典
# 等于把要测的部分测掉了。


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    client = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
async def raw(server: FakeServer) -> AsyncIterator[FakeAsyncRedis]:
    """连同一个 fakeredis server 的裸客户端，用来断言真实落库的 key。"""
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()

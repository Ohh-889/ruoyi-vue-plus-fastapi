"""手机验证码测试用的 fixture。

仓储跑在 fakeredis 上不用替身："一个码只能用一次"和"冷却位占得住占不住"这两条规则正是靠
GETDEL 和 SET NX 实现的，换成内存字典等于把要测的东西测掉了。

发送用 RecordingTransport，走的是真正的 SmsSender（号码校验、脱敏日志都在里面），只是不连
服务商。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from fakeredis import FakeServer

from app.infra.sms import SmsConfig, SmsSender
from app.modules.smscode.constants import CODE_PARAM
from app.modules.smscode.repository import SmsCodeRepository
from app.modules.smscode.service import SmsCodeService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis
from tests.infra.sms.conftest import RecordingTransport

PHONE = "13800138000"
OTHER_PHONE = "13900139000"
TEMPLATE_ID = "SMS_123456"
TTL = timedelta(minutes=5)
RESEND_INTERVAL = timedelta(seconds=60)


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    client = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def repository(redis: FakePrefixedRedis) -> SmsCodeRepository:
    return SmsCodeRepository(redis, ttl=TTL, resend_interval=RESEND_INTERVAL)


@pytest.fixture
def transport() -> RecordingTransport:
    return RecordingTransport()


@pytest.fixture
def sender(transport: RecordingTransport) -> SmsSender:
    return SmsSender(SmsConfig(sign_name="某某科技"), transport=transport)


@pytest.fixture
def service(repository: SmsCodeRepository, sender: SmsSender) -> SmsCodeService:
    return SmsCodeService(
        repository,
        sender,
        template_id=TEMPLATE_ID,
        ttl=TTL,
        resend_interval=RESEND_INTERVAL,
    )


def code_in(transport: RecordingTransport) -> str:
    """从发出去的那条短信里把码抠出来，替代的是"用户看一眼手机"。"""
    params = transport.last.params

    assert CODE_PARAM in params, f"短信变量里没有 {CODE_PARAM}，模板变量名改了？"
    return params[CODE_PARAM]

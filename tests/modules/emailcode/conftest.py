"""邮箱验证码测试用的 fixture。

仓储跑在 fakeredis 上不用替身："一个码只能用一次"和"冷却位占得住占不住"这两条规则正是靠
GETDEL 和 SET NX 实现的，换成内存字典等于把要测的东西测掉了。

发信用 RecordingTransport，走的是真正的 Mailer（拼信、异常翻译都在里面），只是不连 SMTP。
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from fakeredis import FakeServer

from app.infra.mail import MailConfig, Mailer
from app.modules.emailcode.constants import CODE_LENGTH
from app.modules.emailcode.repository import EmailCodeRepository
from app.modules.emailcode.service import EmailCodeService
from tests.infra.mail.conftest import RecordingTransport
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

EMAIL = "alice@example.com"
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
def repository(redis: FakePrefixedRedis) -> EmailCodeRepository:
    return EmailCodeRepository(redis, ttl=TTL, resend_interval=RESEND_INTERVAL)


@pytest.fixture
def transport() -> RecordingTransport:
    return RecordingTransport()


@pytest.fixture
def mailer(transport: RecordingTransport) -> Mailer:
    config = MailConfig(host="smtp.example.com", port=465, from_addr="no-reply@example.com")
    return Mailer(config, transport=transport)


@pytest.fixture
def service(repository: EmailCodeRepository, mailer: Mailer) -> EmailCodeService:
    return EmailCodeService(repository, mailer, ttl=TTL, resend_interval=RESEND_INTERVAL)


def code_in(transport: RecordingTransport) -> str:
    """从发出去的那封信里把码抠出来，替代的是"用户打开邮箱看一眼"。"""
    body = transport.last_message.get_body(preferencelist=("plain",))
    assert body is not None
    found = re.search(rf"\d{{{CODE_LENGTH}}}", str(body.get_content()))

    assert found is not None, "信里没有一串验证码，正文模板变了？"
    return found.group()
